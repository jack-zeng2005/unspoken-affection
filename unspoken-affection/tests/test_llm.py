import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from wuyan_desktop.llm import (
    LLMError,
    PROVIDER_PRESETS,
    OpenAICompatibleClient,
    estimate_usage_text,
    normalize_endpoint,
    should_disable_thinking,
)


class Handler(BaseHTTPRequestHandler):
    mode = "stream"
    last_body = None
    last_auth = None

    def log_message(self, *_args):
        pass

    def do_POST(self):
        cls = type(self)
        length = int(self.headers.get("Content-Length", "0"))
        cls.last_body = self.rfile.read(length).decode("utf-8")
        cls.last_auth = self.headers.get("Authorization")
        payload = json.loads(cls.last_body)
        if cls.mode == "error":
            body = json.dumps({"error": {"message": "bad key"}}).encode("utf-8")
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if cls.mode == "stream":
            chunks = ["你好", "，这是", "流式回复。"]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.end_headers()
            for text in chunks:
                data = {"choices": [{"delta": {"content": text}, "finish_reason": None}]}
                self.wfile.write(("data: " + json.dumps(data, ensure_ascii=False) + "\n\n").encode("utf-8"))
                self.wfile.flush()
            final = {"choices": [{"delta": {}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}}
            self.wfile.write(("data: " + json.dumps(final) + "\n\n").encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        body = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": "普通回复"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
        }, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class LLMClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}/v1"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Handler.mode = "stream"
        Handler.last_body = None
        Handler.last_auth = None

    def client(self):
        return OpenAICompatibleClient(self.base, "secret-key", "test-model", timeout=10)

    def test_normalize_endpoint(self):
        self.assertEqual(normalize_endpoint("https://api.deepseek.com/v1"),
                         "https://api.deepseek.com/v1/chat/completions")
        self.assertEqual(normalize_endpoint("https://api.openai.com/v1/chat/completions"),
                         "https://api.openai.com/v1/chat/completions")
        self.assertEqual(normalize_endpoint("https://example.com/custom"),
                         "https://example.com/custom/chat/completions")
        self.assertEqual(normalize_endpoint("http://127.0.0.1:1234/v1"),
                         "http://127.0.0.1:1234/v1/chat/completions")
        with self.assertRaises(LLMError):
            normalize_endpoint("http://example.com/v1")
        with self.assertRaises(LLMError):
            normalize_endpoint("ftp://example.com/v1")
        with self.assertRaises(LLMError):
            normalize_endpoint("https://example.com/v1?key=abc")

    def test_alibaba_dashscope_preset(self):
        values = dict(PROVIDER_PRESETS)
        self.assertIn("阿里云百炼", values)
        self.assertEqual(
            normalize_endpoint(values["阿里云百炼"]),
            "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        )
        self.assertTrue(should_disable_thinking(
            "https://ws-example.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
            "deepseek-v4.1-flash-1214",
        ))
        self.assertTrue(should_disable_thinking(
            "https://dashscope.aliyuncs.com/compatible-mode/v1", "deepseek-v4-pro"))
        self.assertFalse(should_disable_thinking(
            "https://api.deepseek.com/v1", "deepseek-v4-pro"))
        self.assertFalse(should_disable_thinking(
            "https://dashscope.aliyuncs.com/compatible-mode/v1", "deepseek-v3"))

    def test_stream_request_and_usage(self):
        seen = []
        result = self.client().complete(
            [{"role": "user", "content": "hi"}], max_tokens=100, temperature=0.2,
            stream=True, progress=seen.append,
        )
        self.assertEqual(result.content, "你好，这是流式回复。")
        self.assertEqual(result.finish_reason, "stop")
        self.assertEqual(result.usage["total_tokens"], 7)
        self.assertEqual(Handler.last_auth, "Bearer secret-key")
        body = json.loads(Handler.last_body)
        self.assertEqual(body["model"], "test-model")
        self.assertEqual(body["stream"], True)
        self.assertTrue(seen)
        self.assertIn("total_tokens", json.dumps(result.usage))

    def test_non_stream_json(self):
        Handler.mode = "plain"
        result = self.client().complete(
            [{"role": "user", "content": "hi"}], stream=False,
        )
        self.assertEqual(result.content, "普通回复")
        self.assertEqual(estimate_usage_text(result.usage), " · token 输入 1 / 输出 2 / 合计 3")

    def test_http_error_is_friendly(self):
        Handler.mode = "error"
        with self.assertRaises(LLMError) as caught:
            self.client().complete([{"role": "user", "content": "hi"}], stream=False)
        self.assertIn("401", str(caught.exception))
        self.assertIn("bad key", str(caught.exception))

    def test_missing_configuration(self):
        with self.assertRaises(LLMError):
            OpenAICompatibleClient(self.base, "", "model")
        with self.assertRaises(LLMError):
            OpenAICompatibleClient(self.base, "key", "")


if __name__ == "__main__":
    unittest.main()

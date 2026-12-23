# Answer benchmark: https://github.com/encode/httpx @ 0.28.1

- Commit: `26d48e0634e6ee9cdc0533996db289ce4b430177`
- Language model: qwen2.5-coder:3b
- Embedding model: Qwen/Qwen3-Embedding-0.6B
- Reranker: Alibaba-NLP/gte-reranker-modernbert-base
- Sources per question: up to 8
- Date: 2026-10-04

**Citation accuracy**: the answer cites at least one source known to answer the
question. **Shown** is how often such a source was among those given to the model,
the most citation accuracy could be. **Abstained**: the model said the sources do
not contain the answer. **Rejected citations**: citations the model wrote that
matched no source it was given; the validator removes them from the answer.
**Failed**: the model call itself failed. Time is the median for one answer.

| | Questions | Citation accuracy | Shown | Abstained | Rejected citations | Failed | Time |
|---|---:|---:|---:|---:|---:|---:|---:|
| **All** | 76 | 84.2% | 100.0% | 0.0% | 0.0% | 0 | 3.4 s |
| concept | 28 | 82.1% | 100.0% | 0.0% | 0.0% | 0 | 4.4 s |
| docs | 10 | 80.0% | 100.0% | 0.0% | 0.0% | 0 | 2.9 s |
| hard | 16 | 93.8% | 100.0% | 0.0% | 0.0% | 0 | 2.8 s |
| identifier | 12 | 91.7% | 100.0% | 0.0% | 0.0% | 0 | 3.5 s |
| named | 10 | 70.0% | 100.0% | 0.0% | 0.0% | 0 | 2.8 s |

## Answers that do not cite an expected source (12)

- **id-httptransport-handle-request** (the expected source was shown but not cited): HTTPTransport.handle_request
  - expected: `httpx._transports.default.HTTPTransport.handle_request`
  - cited: `httpx._transports.default.HTTPTransport`
  - answer: `HTTPTransport.handle_request` is a method in the `httpx._transports.default.HTTPTransport` class. It sends a single HTTP request and returns a response. The method takes a `Request` instance as the only argument and returns a `Response` instance. It handles the request by converting it to an `httpc
- **named-basicauth** (the expected source was shown but not cited): Where is the BasicAuth class defined?
  - expected: `httpx._auth.BasicAuth`
  - cited: `httpx._auth`
  - answer: The BasicAuth class is defined in [3].
- **named-map-httpcore-exceptions** (the expected source was shown but not cited): What does map_httpcore_exceptions raise?
  - expected: `httpx._transports.default.map_httpcore_exceptions`
  - cited: `tests.test_exceptions.test_httpcore_all_exceptions_mapped`
  - answer: map_httpcore_exceptions raises an exception if no mapped exception is found [2].
- **named-asgitransport** (the expected source was shown but not cited): Where is ASGITransport implemented?
  - expected: `httpx._transports.asgi.ASGITransport`, `httpx._transports.asgi.ASGITransport.handle_async_request`
  - cited: `httpx._transports.asgi`
  - answer: ASGITransport is implemented in `httpx/_transports/asgi.py` [1].
- **concept-text-encoding** (the expected source was shown but not cited): How is the character set used to decode a response body into text determined?
  - expected: `httpx._models.Response.encoding`, `httpx._models.Response.charset_encoding`
  - cited: `docs/advanced/text-encodings.md`
  - answer: The character set used to decode a response body into text is determined by the following priority: 1. The encoding specified by the charset parameter in the Content-Type header [1]. 2. The encoding as determined by `default_encoding`, which may either be a string like "utf-8" indicating the encodin
- **concept-tls-verification** (the expected source was shown but not cited): Where is TLS certificate verification configured for outgoing connections?
  - expected: `httpx._config.create_ssl_context`
  - cited: `Configuring client instances`
  - answer: TLS certificate verification is configured for outgoing connections in the `verify` parameter of the `Client()` instance [1]. This parameter can be set to `True` to use the default CA bundle [1], or to an `SSLContext` instance [1].
- **concept-callbacks** (the expected source was shown but not cited): Where are the user's registered callbacks run before a request is sent and after a response arrives?
  - expected: `httpx._client.Client._send_handling_redirects`, `httpx._client.AsyncClient._send_handling_redirects`
  - cited: `docs/advanced/event-hooks.md`
  - answer: Users' registered callbacks are run before a request is sent and after a response arrives in the `httpx.Client` class. This is done through the `event_hooks` property, which allows you to set event hooks for the 'request' and 'response' events. The callbacks are executed in the order they are regist
- **concept-cli-download** (the expected source was shown but not cited): How does the command line tool save a response body to a file?
  - expected: `httpx._main.download_response`
  - cited: `httpx._main.main`
  - answer: The command line tool saves a response body to a file using the `--download` option [1]. This option specifies a file to which the response content will be written instead of being displayed.
- **concept-in-process-wsgi** (the expected source was shown but not cited): How is a Python web application called directly, without opening a network connection?
  - expected: `httpx._transports.wsgi.WSGITransport.handle_request`, `httpx._transports.wsgi.WSGITransport`, `httpx._transports.asgi.ASGITransport.handle_async_request`, `httpx._transports.asgi.ASGITransport`
  - cited: `WSGI Transport`
  - answer: A Python web application can be called directly without opening a network connection using the WSGI protocol [2]. This is particularly useful for two main use-cases: * Using `httpx` as a client inside test cases. * Mocking out external services during tests or in dev or staging environments. [2]
- **hard-reexport-statuserror** (the expected source was shown but not cited): httpx.HTTPStatusError
  - expected: `httpx._exceptions.HTTPStatusError`
  - cited: `httpx._exceptions.HTTPError`, `QuickStart > Exceptions`
  - answer: `httpx.HTTPStatusError` is a subclass of `httpx.HTTPError` [2]. It is raised when a response has an error HTTP status of 4xx or 5xx [2]. An expired token raises `TokenExpiredError` [2][4].
- **docs-http2** (the expected source was shown but not cited): How do I turn on HTTP/2 support?
  - expected: `docs/http2.md::HTTP/2 > Enabling HTTP/2`, `docs/http2.md::HTTP/2`
  - cited: `HTTP/2 > Inspecting the HTTP version`, `Installation`
  - answer: To turn on HTTP/2 support, install the optional HTTP/2 dependencies using `pip install httpx[http2]` [2]. Then, instantiate a client with HTTP/2 support enabled using `client = httpx.AsyncClient(http2=True)` [2][4].
- **docs-multipart-upload** (the expected source was shown but not cited): How do I upload a file as multipart form data?
  - expected: `docs/quickstart.md::QuickStart > Sending Multipart File Uploads`, `docs/advanced/clients.md::Multipart file encoding`
  - cited: `httpx._multipart.FileField.__init__`
  - answer: To upload a file as multipart form data, you can use the `files` parameter in the `httpx.Request` method. This parameter should be a dictionary where the keys are the names of the form fields and the values are either file-like objects or tuples containing the file name, file-like object, and MIME t

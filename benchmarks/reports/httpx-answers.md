# Answer benchmark: https://github.com/encode/httpx @ 0.28.1

- Commit: `26d48e0634e6ee9cdc0533996db289ce4b430177`
- Language model: qwen2.5-coder:3b
- Embedding model: Qwen/Qwen3-Embedding-0.6B
- Reranker: Alibaba-NLP/gte-reranker-modernbert-base
- Sources per question: up to 8
- Date: 2026-10-05

**Citation accuracy**: the answer cites at least one source known to answer the
question. **Shown** is how often such a source was among those given to the model,
the most citation accuracy could be. **Abstained**: the model said the sources do
not contain the answer. **Rejected citations**: citations the model wrote that
matched no source it was given; the validator removes them from the answer.
**Failed**: the model call itself failed. Time is the median for one answer.

| | Questions | Citation accuracy | Shown | Abstained | Rejected citations | Failed | Time |
|---|---:|---:|---:|---:|---:|---:|---:|
| **All** | 76 | 88.2% | 100.0% | 0.0% | 0.0% | 0 | 2.0 s |
| concept | 28 | 85.7% | 100.0% | 0.0% | 0.0% | 0 | 2.3 s |
| docs | 10 | 80.0% | 100.0% | 0.0% | 0.0% | 0 | 3.0 s |
| hard | 16 | 93.8% | 100.0% | 0.0% | 0.0% | 0 | 1.6 s |
| identifier | 12 | 100.0% | 100.0% | 0.0% | 0.0% | 0 | 1.8 s |
| named | 10 | 80.0% | 100.0% | 0.0% | 0.0% | 0 | 1.8 s |

## Answers that do not cite an expected source (9)

- **named-basicauth** (the expected source was shown but not cited): Where is the BasicAuth class defined?
  - expected: `httpx._auth.BasicAuth`
  - cited: `httpx._auth`
  - answer: The BasicAuth class is defined in the httpx._auth module [3].
- **named-asgitransport** (the expected source was shown but not cited): Where is ASGITransport implemented?
  - expected: `httpx._transports.asgi.ASGITransport`, `httpx._transports.asgi.ASGITransport.handle_async_request`
  - cited: `httpx._transports.asgi`
  - answer: ASGITransport is implemented in the `httpx/_transports/asgi.py` file [1].
- **concept-text-encoding** (the expected source was shown but not cited): How is the character set used to decode a response body into text determined?
  - expected: `httpx._models.Response.encoding`, `httpx._models.Response.charset_encoding`
  - cited: `docs/advanced/text-encodings.md`
  - answer: When accessing `response.text`, we need to decode the response bytes into a unicode text representation. By default `httpx` will use `"charset"` information included in the response `Content-Type` header to determine how the response bytes should be decoded into text. In cases where no charset infor
- **concept-tls-verification** (the expected source was shown but not cited): Where is TLS certificate verification configured for outgoing connections?
  - expected: `httpx._config.create_ssl_context`
  - cited: `Configuring client instances`, `tests.test_config.test_load_ssl_config_verify_directory`, `Working with `SSL_CERT_FILE` and `SSL_CERT_DIR``
  - answer: TLS certificate verification is configured for outgoing connections by passing a `verify` parameter to the `Client()` instance. This parameter can be set to `True` to use the default CA bundle, `False` to disable verification, or an `SSLContext` instance for more complex configurations. The default 
- **concept-callbacks** (the expected source was shown but not cited): Where are the user's registered callbacks run before a request is sent and after a response arrives?
  - expected: `httpx._client.Client._send_handling_redirects`, `httpx._client.AsyncClient._send_handling_redirects`
  - cited: `docs/advanced/event-hooks.md`
  - answer: HTTPX allows you to register "event hooks" with the client, that are called every time a particular type of event takes place. These hooks are run before a request is sent and after a response arrives. [1].
- **concept-in-process-wsgi** (the expected source was shown but not cited): How is a Python web application called directly, without opening a network connection?
  - expected: `httpx._transports.wsgi.WSGITransport.handle_request`, `httpx._transports.wsgi.WSGITransport`, `httpx._transports.asgi.ASGITransport.handle_async_request`, `httpx._transports.asgi.ASGITransport`
  - cited: `WSGI Transport`, `ASGI Transport`
  - answer: You can configure an `httpx` client to call directly into a Python web application using the WSGI protocol. This is particularly useful for two main use-cases: * Using `httpx` as a client inside test cases. * Mocking out external services during tests or in dev or staging environments. [2][3]
- **hard-reexport-statuserror** (the expected source was shown but not cited): httpx.HTTPStatusError
  - expected: `httpx._exceptions.HTTPStatusError`
  - cited: `httpx._exceptions.HTTPError`, `httpx._exceptions.HTTPStatusError.__init__`
  - answer: `httpx.HTTPStatusError` is a subclass of `httpx.HTTPError` that is raised when a response has an error HTTP status of 4xx or 5xx. It includes a `.request` attribute and a `.response` attribute. [2][3].
- **docs-http2** (the expected source was shown but not cited): How do I turn on HTTP/2 support?
  - expected: `docs/http2.md::HTTP/2 > Enabling HTTP/2`, `docs/http2.md::HTTP/2`
  - cited: `HTTP/2 > Inspecting the HTTP version`, `Installation`
  - answer: To turn on HTTP/2 support, install the optional HTTP/2 dependencies using `pip install httpx[http2]` [2]. Then, instantiate a client with HTTP/2 support enabled using `client = httpx.AsyncClient(http2=True)` [2][4].
- **docs-multipart-upload** (the expected source was shown but not cited): How do I upload a file as multipart form data?
  - expected: `docs/quickstart.md::QuickStart > Sending Multipart File Uploads`, `docs/advanced/clients.md::Multipart file encoding`
  - cited: `httpx._multipart.FileField.__init__`, `tests.test_multipart.test_multipart`, `tests.test_content.test_multipart_files_content`
  - answer: To upload a file as multipart form data, you can pass a dictionary with the name of the payloads as keys and either a tuple of elements or a file-like object or a string as values. [1][2]. The tuple must have between 2 and 3 elements: the first element is an optional file name which can be set to `N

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
| **All** | 76 | 73.7% | 100.0% | 9.2% | 0.0% | 0 | 3.6 s |
| concept | 28 | 60.7% | 100.0% | 17.9% | 0.0% | 0 | 3.8 s |
| docs | 10 | 80.0% | 100.0% | 0.0% | 0.0% | 0 | 4.4 s |
| hard | 16 | 81.2% | 100.0% | 12.5% | 0.0% | 0 | 3.9 s |
| identifier | 12 | 91.7% | 100.0% | 0.0% | 0.0% | 0 | 2.3 s |
| named | 10 | 70.0% | 100.0% | 0.0% | 0.0% | 0 | 1.9 s |

## Answers that do not cite an expected source (20)

- **id-httptransport-handle-request** (the expected source was shown but not cited): HTTPTransport.handle_request
  - expected: `httpx._transports.default.HTTPTransport.handle_request`
  - cited: `httpx._transports.default.HTTPTransport`
  - answer: `HTTPTransport.handle_request` is a method in the `httpx._transports.default.HTTPTransport` class. It sends a single HTTP request and returns a response. The method takes a `Request` instance as the only argument and returns a `Response` instance. It is used to handle HTTP requests in the `httpx` li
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
- **concept-redirect-limit** (abstained): Where does the client give up after following too many redirects?
  - expected: `httpx._client.Client._send_handling_redirects`, `httpx._client.AsyncClient._send_handling_redirects`
  - cited: nothing
  - answer: I could not find this in the indexed sources.
- **concept-base-url-merge** (the expected source was shown but not cited): How is a relative request path combined with the base address configured on the client?
  - expected: `httpx._client.BaseClient._merge_url`
  - cited: nothing
  - answer: A relative request path is combined with the base address configured on the client by using the `_merge_url` method in the `BaseClient` class. This method appends the relative path to the base URL, ensuring that the base URL ends in a '/' separator and that any leading '/' from the relative path is 
- **concept-transport-selection** (the expected source was shown but not cited): How does the client pick which transport or proxy handles a given request address?
  - expected: `httpx._client.Client._transport_for_url`, `httpx._client.AsyncClient._transport_for_url`
  - cited: `Requests Compatibility Guide > Proxy keys`
  - answer: The client picks which transport or proxy handles a given request address by checking the mounts argument in `httpx.Client` or `httpx.AsyncClient`. It uses the full URL schemes to map to a selection of different transports or proxies. This is different from the `requests` usage of `proxies={"http":.
- **concept-text-encoding** (the expected source was shown but not cited): How is the character set used to decode a response body into text determined?
  - expected: `httpx._models.Response.encoding`, `httpx._models.Response.charset_encoding`
  - cited: nothing
  - answer: The character set used to decode a response body into text is determined by the following priority: 1. The encoding specified by the `charset` parameter in the `Content-Type` header. 2. The encoding specified by the `default_encoding` argument on the response. 3. The encoding determined by `default_
- **concept-gzip** (abstained): How are gzip compressed response bodies decompressed?
  - expected: `httpx._decoders.GZipDecoder`, `httpx._decoders.GZipDecoder.decode`
  - cited: nothing
  - answer: I could not find this in the indexed sources.
- **concept-multiple-encodings** (abstained): What happens when a response was compressed with several encodings one after another?
  - expected: `httpx._decoders.MultiDecoder`, `httpx._decoders.MultiDecoder.decode`, `httpx._models.Response._get_content_decoder`
  - cited: nothing
  - answer: I could not find this in the indexed sources.
- **concept-line-splitting** (abstained): Where is streamed text split into lines when a line break falls between two chunks?
  - expected: `httpx._decoders.LineDecoder.decode`, `httpx._decoders.LineDecoder`
  - cited: nothing
  - answer: I could not find this in the indexed sources.
- **concept-tls-verification** (the expected source was shown but not cited): Where is TLS certificate verification configured for outgoing connections?
  - expected: `httpx._config.create_ssl_context`
  - cited: `Configuring client instances`
  - answer: TLS certificate verification is configured for outgoing connections in the `verify` parameter of the `Client()` instance when instantiating the client. By default, the [certifi CA bundle](https://certifiio.readthedocs.io/en/latest/) is used for SSL verification [1]. For more complex configurations, 
- **concept-callbacks** (the expected source was shown but not cited): Where are the user's registered callbacks run before a request is sent and after a response arrives?
  - expected: `httpx._client.Client._send_handling_redirects`, `httpx._client.AsyncClient._send_handling_redirects`
  - cited: nothing
  - answer: The user's registered callbacks are run before a request is sent and after a response arrives in the `httpx.Client` class. This is done through the `event_hooks` property, which allows you to set event hooks for the 'request' and 'response' events. The callbacks are executed in the order they are re
- **concept-cli-download** (the expected source was shown but not cited): How does the command line tool save a response body to a file?
  - expected: `httpx._main.download_response`
  - cited: `httpx._main.main`
  - answer: The command line tool saves a response body to a file using the `--download` option [1]. This option specifies a file to which the response content will be written instead of being displayed.
- **concept-in-process-wsgi** (abstained): How is a Python web application called directly, without opening a network connection?
  - expected: `httpx._transports.wsgi.WSGITransport.handle_request`, `httpx._transports.wsgi.WSGITransport`, `httpx._transports.asgi.ASGITransport.handle_async_request`, `httpx._transports.asgi.ASGITransport`
  - cited: nothing
  - answer: I could not find this in the indexed sources.
- **hard-reexport-statuserror** (the expected source was shown but not cited): httpx.HTTPStatusError
  - expected: `httpx._exceptions.HTTPStatusError`
  - cited: `httpx._exceptions.HTTPError`, `httpx._models.Response.raise_for_status`
  - answer: httpx.HTTPStatusError is a subclass of HTTPError [2]. It is raised by response.raise_for_status() on responses which are not a 2xx success code [5]. It includes both a.request and a.response attribute [5].
- **hard-lowercase-asyncclient** (abstained): asyncclient
  - expected: `httpx._client.AsyncClient`
  - cited: nothing
  - answer: I could not find this in the indexed sources.
- **hard-words-byte-chunker** (abstained): byte chunker
  - expected: `httpx._decoders.ByteChunker`
  - cited: nothing
  - answer: I could not find this in the indexed sources.
- **docs-trio** (the expected source was shown but not cited): Can I use the async client with trio?
  - expected: `docs/async.md::Async Support > Supported async environments > [Trio](https://github.com/python-trio/trio)`
  - cited: `Async Support > Supported async environments`
  - answer: Yes, you can use the async client with trio. The `httpx` library supports trio as an async environment, and it will auto-detect which of those two to use as the backend for socket operations and concurrency primitives. [4]
- **docs-multipart-upload** (the expected source was shown but not cited): How do I upload a file as multipart form data?
  - expected: `docs/quickstart.md::QuickStart > Sending Multipart File Uploads`, `docs/advanced/clients.md::Multipart file encoding`
  - cited: nothing
  - answer: To upload a file as multipart form data, you can use the `files` parameter in the `httpx.Request` method. This parameter should be a dictionary where the keys are the names of the form fields and the values are either file-like objects or tuples containing the file name, file-like object, and MIME t

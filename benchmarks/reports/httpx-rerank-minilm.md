# Retrieval benchmark: https://github.com/encode/httpx @ 0.28.1

- Commit: `26d48e0634e6ee9cdc0533996db289ce4b430177`
- Questions: 76
- Embedding model: Qwen/Qwen3-Embedding-0.6B
- Reranker: cross-encoder/ms-marco-MiniLM-L6-v2
- Date: 2026-10-06

A question counts as answered at K when one of its expected sources (a specific
function, class or documentation section) is among the first K results.
**File Recall@10** is the lenient version: a result from the right file is enough.
MRR is the mean of 1/rank of the first expected source, 0 when it is missing.
Time is the median for one query, end to end.

## Overall

| Mode | Recall@1 | Recall@5 | Recall@10 | MRR | File Recall@10 | Time |
|---|---:|---:|---:|---:|---:|---:|
| symbol | 43.4% | 43.4% | 43.4% | 0.434 | 43.4% | 11 ms |
| keyword | 35.5% | 53.9% | 65.8% | 0.434 | 82.9% | 15 ms |
| semantic | 46.1% | 82.9% | 92.1% | 0.594 | 97.4% | 60 ms |
| hybrid | 72.4% | 90.8% | 93.4% | 0.788 | 96.1% | 79 ms |
| hybrid + rerank | 68.4% | 85.5% | 89.5% | 0.752 | 92.1% | 136 ms |

## Recall@1 by category

| Category | Questions | symbol | keyword | semantic | hybrid | hybrid + rerank |
|---|---:|---:|---:|---:|---:|---:|
| concept | 28 | 0.0% | 25.0% | 28.6% | 35.7% | 25.0% |
| docs | 10 | 0.0% | 50.0% | 90.0% | 80.0% | 100.0% |
| hard | 16 | 100.0% | 31.2% | 31.2% | 93.8% | 100.0% |
| identifier | 12 | 100.0% | 25.0% | 41.7% | 100.0% | 100.0% |
| named | 10 | 50.0% | 70.0% | 80.0% | 100.0% | 70.0% |

## Recall@10 by category

| Category | Questions | symbol | keyword | semantic | hybrid | hybrid + rerank |
|---|---:|---:|---:|---:|---:|---:|
| concept | 28 | 0.0% | 60.7% | 89.3% | 82.1% | 75.0% |
| docs | 10 | 0.0% | 90.0% | 100.0% | 100.0% | 100.0% |
| hard | 16 | 100.0% | 43.8% | 87.5% | 100.0% | 100.0% |
| identifier | 12 | 100.0% | 66.7% | 100.0% | 100.0% | 100.0% |
| named | 10 | 50.0% | 90.0% | 90.0% | 100.0% | 90.0% |

## Misses: symbol (43 of 76)

- **named-basicauth**: Where is the BasicAuth class defined?
  - expected: `httpx._auth.BasicAuth`
  - got: no results
- **named-iter-lines**: Show me the implementation of Response.iter_lines
  - expected: `httpx._models.Response.iter_lines`
  - got: no results
- **named-urlpattern-matches**: How does URLPattern decide whether a URL matches?
  - expected: `httpx._utils.URLPattern.matches`, `httpx._utils.URLPattern`
  - got: no results
- **named-timeout-constructor**: What arguments does the Timeout constructor accept?
  - expected: `httpx._config.Timeout.__init__`, `httpx._config.Timeout`
  - got: no results
- **named-normalize-path**: What does the normalize_path function do with dot segments?
  - expected: `httpx._urlparse.normalize_path`
  - got: no results
- **concept-redirect-limit**: Where does the client give up after following too many redirects?
  - expected: `httpx._client.Client._send_handling_redirects`, `httpx._client.AsyncClient._send_handling_redirects`
  - got: no results
- **concept-redirect-method**: How is the HTTP method changed when following a 303 See Other response?
  - expected: `httpx._client.BaseClient._redirect_method`
  - got: no results
- **concept-redirect-strip-auth**: Which headers are dropped when a redirect points to a different origin?
  - expected: `httpx._client.BaseClient._redirect_headers`
  - got: no results
- **concept-base-url-merge**: How is a relative request path combined with the base address configured on the client?
  - expected: `httpx._client.BaseClient._merge_url`
  - got: no results
- **concept-env-proxies**: Where are proxy settings read from environment variables?
  - expected: `httpx._utils.get_environment_proxies`, `httpx._client.BaseClient._get_proxy_map`
  - got: `tests.conftest.ENVIRONMENT_VARIABLES`
- **concept-digest-hash**: How is the response hash for digest authentication computed?
  - expected: `httpx._auth.DigestAuth._build_auth_header`
  - got: no results
- **concept-challenge-parsing**: Where is the WWW-Authenticate challenge from the server parsed?
  - expected: `httpx._auth.DigestAuth._parse_challenge`
  - got: no results
- **concept-basic-credentials**: How are the username and password encoded into the Authorization header for basic authentication?
  - expected: `httpx._auth.BasicAuth._build_auth_header`
  - got: no results
- **concept-transport-selection**: How does the client pick which transport or proxy handles a given request address?
  - expected: `httpx._client.Client._transport_for_url`, `httpx._client.AsyncClient._transport_for_url`
  - got: no results
- **concept-text-encoding**: How is the character set used to decode a response body into text determined?
  - expected: `httpx._models.Response.encoding`, `httpx._models.Response.charset_encoding`
  - got: `tests.models.test_responses.test_response_decode_text_using_autodetect`
- **concept-error-status**: What error is raised when a response comes back with a 4xx or 5xx status?
  - expected: `httpx._models.Response.raise_for_status`, `httpx._exceptions.HTTPStatusError`
  - got: no results
- **concept-gzip**: How are gzip compressed response bodies decompressed?
  - expected: `httpx._decoders.GZipDecoder`, `httpx._decoders.GZipDecoder.decode`
  - got: no results
- **concept-multiple-encodings**: What happens when a response was compressed with several encodings one after another?
  - expected: `httpx._decoders.MultiDecoder`, `httpx._decoders.MultiDecoder.decode`, `httpx._models.Response._get_content_decoder`
  - got: no results
- **concept-line-splitting**: Where is streamed text split into lines when a line break falls between two chunks?
  - expected: `httpx._decoders.LineDecoder.decode`, `httpx._decoders.LineDecoder`
  - got: no results
- **concept-upload-content-type**: How is the content type of an uploaded file guessed from its filename?
  - expected: `httpx._multipart._guess_content_type`, `httpx._multipart.FileField.__init__`
  - got: no results
- **concept-tls-verification**: Where is TLS certificate verification configured for outgoing connections?
  - expected: `httpx._config.create_ssl_context`
  - got: no results
- **concept-exception-translation**: How are errors from the underlying networking library turned into this library's own exception types?
  - expected: `httpx._transports.default.map_httpcore_exceptions`, `httpx._transports.default._load_httpcore_exceptions`
  - got: no results
- **concept-mask-secrets**: Where are credentials hidden when headers are printed or logged?
  - expected: `httpx._models._obfuscate_sensitive_headers`, `httpx._models.Headers.__repr__`
  - got: no results
- **concept-store-cookies**: How do cookies set by a server response end up in the client's cookie jar?
  - expected: `httpx._models.Cookies.extract_cookies`
  - got: no results
- **concept-idna**: Where are international domain names converted to their ASCII form?
  - expected: `httpx._urlparse.encode_host`
  - got: no results
- **concept-json-body**: How is a JSON request body serialized and which content type is sent with it?
  - expected: `httpx._content.encode_json`
  - got: no results
- **concept-callbacks**: Where are the user's registered callbacks run before a request is sent and after a response arrives?
  - expected: `httpx._client.Client._send_handling_redirects`, `httpx._client.AsyncClient._send_handling_redirects`
  - got: no results
- **concept-elapsed**: How is the time between sending a request and finishing the response measured?
  - expected: `httpx._client.BoundSyncStream.close`, `httpx._client.BoundAsyncStream.aclose`, `httpx._client.BoundSyncStream`, `httpx._client.BoundAsyncStream`, `httpx._client.Client._send_single_request`, `httpx._client.AsyncClient._send_single_request`
  - got: no results
- **concept-cli-download**: How does the command line tool save a response body to a file?
  - expected: `httpx._main.download_response`
  - got: no results
- **concept-in-process-wsgi**: How is a Python web application called directly, without opening a network connection?
  - expected: `httpx._transports.wsgi.WSGITransport.handle_request`, `httpx._transports.wsgi.WSGITransport`, `httpx._transports.asgi.ASGITransport.handle_async_request`, `httpx._transports.asgi.ASGITransport`
  - got: no results
- **concept-cookie-conflict**: What happens when two cookies share a name but belong to different domains?
  - expected: `httpx._models.Cookies.get`, `httpx._exceptions.CookieConflict`
  - got: no results
- **concept-default-port**: Where is the port dropped from an address when it is the standard one for the scheme?
  - expected: `httpx._urlparse.normalize_port`
  - got: no results
- **concept-pagination-links**: How are the next and previous page references in a response's Link header parsed?
  - expected: `httpx._models._parse_header_links`, `httpx._models.Response.links`
  - got: no results
- **docs-http2**: How do I turn on HTTP/2 support?
  - expected: `docs/http2.md::HTTP/2 > Enabling HTTP/2`, `docs/http2.md::HTTP/2`
  - got: no results
- **docs-disable-timeouts**: How can I switch timeouts off completely?
  - expected: `docs/advanced/timeouts.md::Setting and disabling timeouts`, `docs/quickstart.md::QuickStart > Timeouts`
  - got: no results
- **docs-client-certificate**: How do I present a client certificate to the server?
  - expected: `docs/advanced/ssl.md::Client side certificates`
  - got: no results
- **docs-no-proxy**: Which environment variable makes some hosts bypass the proxy?
  - expected: `docs/environment_variables.md::Environment Variables > Proxies > `NO_PROXY``, `docs/advanced/transports.md::Mounting transports > No-proxy support`
  - got: `tests.conftest.ENVIRONMENT_VARIABLES`
- **docs-socks**: How do I send requests through a SOCKS proxy?
  - expected: `docs/advanced/proxies.md::SOCKS`
  - got: no results
- **docs-mocking**: How can I test my code without making real network calls?
  - expected: `docs/advanced/transports.md::Mock transports`, `docs/compatibility.md::Requests Compatibility Guide > Mocking`
  - got: no results
- **docs-requests-redirects**: How does redirect behaviour differ from the requests library?
  - expected: `docs/compatibility.md::Requests Compatibility Guide > Redirects`
  - got: no results
- **docs-download-progress**: How do I show a progress bar while downloading a large file?
  - expected: `docs/advanced/clients.md::Monitoring download progress`
  - got: no results
- **docs-trio**: Can I use the async client with trio?
  - expected: `docs/async.md::Async Support > Supported async environments > [Trio](https://github.com/python-trio/trio)`
  - got: `tests.client.test_async_client`
- **docs-multipart-upload**: How do I upload a file as multipart form data?
  - expected: `docs/quickstart.md::QuickStart > Sending Multipart File Uploads`, `docs/advanced/clients.md::Multipart file encoding`
  - got: `tests.test_content.test_multipart_data_and_files_content`, `tests.test_multipart.test_multipart_file_tuple`, `httpx._content.encode_multipart_data`

## Misses: keyword (26 of 76)

- **id-asyncclient**: AsyncClient
  - expected: `httpx._client.AsyncClient`
  - got: `Async Support > API Differences > Making requests`, `Developer Interface > `AsyncClient``, `Async Support > API Differences > Opening and closing clients`
- **id-digestauth**: DigestAuth
  - expected: `httpx._auth.DigestAuth`
  - got: `httpx._auth.DigestAuth.__init__`, `httpx._auth.DigestAuth._resolve_qop`, `httpx._auth.DigestAuth._get_client_nonce`
- **id-queryparams**: QueryParams
  - expected: `httpx._urls.QueryParams`
  - got: `httpx._urls.QueryParams.merge`, `tests.models.test_queryparams.test_queryparams`, `tests.models.test_queryparams.test_queryparam_types`
- **id-urlparse-qualified**: httpx._urlparse.urlparse
  - expected: `httpx._urlparse.urlparse`
  - got: `httpx._urlparse.PERCENT`, `httpx._urlparse.ParseResult`, `httpx._urlparse.percent_encoded`
- **named-timeout-constructor**: What arguments does the Timeout constructor accept?
  - expected: `httpx._config.Timeout.__init__`, `httpx._config.Timeout`
  - got: `httpx._client.BaseClient.build_request`, `Changelog > 0.20.0 (13th October, 2021) > Changed`, `Changelog > 0.14.0 (August 7th, 2020) > Changed`
- **concept-redirect-method**: How is the HTTP method changed when following a 303 See Other response?
  - expected: `httpx._client.BaseClient._redirect_method`
  - got: `tests.models.test_responses.test_raise_for_status`, `tests.client.test_redirects.test_next_request`, `tests.client.test_redirects.test_async_next_request`
- **concept-basic-credentials**: How are the username and password encoded into the Authorization header for basic authentication?
  - expected: `httpx._auth.BasicAuth._build_auth_header`
  - got: `Basic authentication`, `Changelog > 0.7.5 (October 10, 2019) > Fixed`, `httpx._auth.NetRCAuth.auth_flow`
- **concept-gzip**: How are gzip compressed response bodies decompressed?
  - expected: `httpx._decoders.GZipDecoder`, `httpx._decoders.GZipDecoder.decode`
  - got: `tests.test_decoders.test_zlib`, `tests.test_decoders.test_deflate`, `tests.test_decoders.test_multi`
- **concept-multiple-encodings**: What happens when a response was compressed with several encodings one after another?
  - expected: `httpx._decoders.MultiDecoder`, `httpx._decoders.MultiDecoder.decode`, `httpx._models.Response._get_content_decoder`
  - got: `Using auto-detection`, `docs/advanced/text-encodings.md`, `Using an explicit encoding`
- **concept-exception-translation**: How are errors from the underlying networking library turned into this library's own exception types?
  - expected: `httpx._transports.default.map_httpcore_exceptions`, `httpx._transports.default._load_httpcore_exceptions`
  - got: `Dependencies`, `Requests Compatibility Guide > Networking layer`, `Dependencies`
- **concept-mask-secrets**: Where are credentials hidden when headers are printed or logged?
  - expected: `httpx._models._obfuscate_sensitive_headers`, `httpx._models.Headers.__repr__`
  - got: `Changelog > 0.7.5 (October 10, 2019) > Fixed`, `httpx._auth.NetRCAuth.auth_flow`, `httpx._config.Proxy.__init__`
- **concept-json-body**: How is a JSON request body serialized and which content type is sent with it?
  - expected: `httpx._content.encode_json`
  - got: `httpx._main.main`, `httpx._models.Request.__init__`, `tests.models.test_requests.test_read_and_stream_data`
- **concept-callbacks**: Where are the user's registered callbacks run before a request is sent and after a response arrives?
  - expected: `httpx._client.Client._send_handling_redirects`, `httpx._client.AsyncClient._send_handling_redirects`
  - got: `docs/advanced/event-hooks.md`, `Requests Compatibility Guide > Event Hooks`, `HTTP/2`
- **concept-elapsed**: How is the time between sending a request and finishing the response measured?
  - expected: `httpx._client.BoundSyncStream.close`, `httpx._client.BoundAsyncStream.aclose`, `httpx._client.BoundSyncStream`, `httpx._client.BoundAsyncStream`, `httpx._client.Client._send_single_request`, `httpx._client.AsyncClient._send_single_request`
  - got: `Developer Interface > `Response``, `Proxy mechanisms > FORWARD vs TUNNEL`, `Changelog > 0.20.0 (13th October, 2021)`
- **concept-cli-download**: How does the command line tool save a response body to a file?
  - expected: `httpx._main.download_response`
  - got: `httpx._main.main`, `tests.test_decoders.test_zlib`, `tests.test_decoders.test_deflate`
- **concept-in-process-wsgi**: How is a Python web application called directly, without opening a network connection?
  - expected: `httpx._transports.wsgi.WSGITransport.handle_request`, `httpx._transports.wsgi.WSGITransport`, `httpx._transports.asgi.ASGITransport.handle_async_request`, `httpx._transports.asgi.ASGITransport`
  - got: `Extensions > Response Extensions > `"network_stream"``, `WSGI Transport`, `ASGI Transport`
- **hard-short-url**: URL
  - expected: `httpx._urls.URL`
  - got: `tests.models.test_url.test_url_copywith_raw_path`, `tests.models.test_url.test_url_join_rfc3986`, `tests.models.test_url.test_basic_url`
- **hard-short-codes**: codes
  - expected: `httpx._status_codes.codes`
  - got: `httpx._status_codes`, `httpx._status_codes.codes.is_redirect`, `httpx._status_codes.codes.is_informational`
- **hard-short-auth**: Auth
  - expected: `httpx._auth.Auth`
  - got: `httpx._client.BaseClient._build_auth`, `tests.client.test_auth`, `tests.client.test_auth.test_digest_auth_qop_including_spaces_and_auth_returns_auth`
- **hard-similar-client**: Client
  - expected: `httpx._client.Client`
  - got: `tests.client.test_queryparams.test_client_queryparams_string`, `tests.client.test_client.test_client_closed_state_using_with_block`, `tests.client.test_client.test_client_closed_state_using_implicit_open`
- **hard-reexport-client**: httpx.Client
  - expected: `httpx._client.Client`
  - got: `tests.client.test_queryparams.test_client_queryparams_string`, `tests.client.test_client.unmounted`, `tests.client.test_client.mounted`
- **hard-reexport-get**: httpx.get
  - expected: `httpx._api.get`
  - got: `QuickStart`, `Environment Variables > Proxies > `NO_PROXY``, `tests.models.test_queryparams.test_queryparams`
- **hard-typo-digestauth**: DigestAuht
  - expected: `httpx._auth.DigestAuth`
  - got: `tests.client.test_auth.test_digest_auth_no_specified_qop`, `tests.client.test_auth.test_digest_auth`, `tests.test_auth`
- **hard-lowercase-asyncclient**: asyncclient
  - expected: `httpx._client.AsyncClient`
  - got: `Async Support > API Differences > Making requests`, `Developer Interface > `AsyncClient``, `httpx._client.AsyncClient.aclose`
- **hard-similar-headers-get**: Headers.get
  - expected: `httpx._models.Headers.get`
  - got: `tests.models.test_headers.test_multiple_headers`, `tests.client.test_headers.test_is_https_redirect`, `tests.client.test_headers.test_is_not_https_redirect`
- **docs-client-certificate**: How do I present a client certificate to the server?
  - expected: `docs/advanced/ssl.md::Client side certificates`
  - got: `Contributing > Development proxy setup`, `Contributing > Development proxy setup`, `Changelog > 0.21.0 (15th November, 2021) > Added`

## Misses: semantic (6 of 76)

- **named-default-max-redirects**: What is the value of DEFAULT_MAX_REDIRECTS?
  - expected: `httpx._config.DEFAULT_MAX_REDIRECTS`, `httpx._config`
  - got: `tests.client.test_redirects.test_sync_too_many_redirects`, `httpx._exceptions.TooManyRedirects`, `tests.client.test_redirects.test_async_too_many_redirects`
- **concept-multiple-encodings**: What happens when a response was compressed with several encodings one after another?
  - expected: `httpx._decoders.MultiDecoder`, `httpx._decoders.MultiDecoder.decode`, `httpx._models.Response._get_content_decoder`
  - got: `tests.test_decoders.test_multi`, `tests.test_decoders.test_deflate`, `tests.test_decoders.test_zlib`
- **concept-exception-translation**: How are errors from the underlying networking library turned into this library's own exception types?
  - expected: `httpx._transports.default.map_httpcore_exceptions`, `httpx._transports.default._load_httpcore_exceptions`
  - got: `httpx._exceptions.NetworkError`, `httpx._exceptions.ReadError`, `httpx._exceptions.WriteError`
- **concept-callbacks**: Where are the user's registered callbacks run before a request is sent and after a response arrives?
  - expected: `httpx._client.Client._send_handling_redirects`, `httpx._client.AsyncClient._send_handling_redirects`
  - got: `docs/advanced/event-hooks.md`, `Requests Compatibility Guide > Event Hooks`, `httpx._client.BaseClient.event_hooks`
- **hard-short-codes**: codes
  - expected: `httpx._status_codes.codes`
  - got: `httpx._status_codes`, `Requests Compatibility Guide > Status Codes`, `httpx._status_codes.codes.__str__`
- **hard-short-auth**: Auth
  - expected: `httpx._auth.Auth`
  - got: `httpx._client.BaseClient.auth`, `Third Party Packages > Plugins > Authlib`, `httpx._client.BaseClient._build_auth`

## Misses: hybrid (5 of 76)

- **concept-gzip**: How are gzip compressed response bodies decompressed?
  - expected: `httpx._decoders.GZipDecoder`, `httpx._decoders.GZipDecoder.decode`
  - got: `tests.test_decoders.test_gzip`, `tests.test_decoders.test_zlib`, `tests.test_decoders.test_multi`
- **concept-multiple-encodings**: What happens when a response was compressed with several encodings one after another?
  - expected: `httpx._decoders.MultiDecoder`, `httpx._decoders.MultiDecoder.decode`, `httpx._models.Response._get_content_decoder`
  - got: `tests.test_decoders.test_multi_with_identity`, `tests.test_decoders.test_multi`, `tests.test_decoders.test_deflate`
- **concept-exception-translation**: How are errors from the underlying networking library turned into this library's own exception types?
  - expected: `httpx._transports.default.map_httpcore_exceptions`, `httpx._transports.default._load_httpcore_exceptions`
  - got: `httpx._exceptions`, `httpx._exceptions.TimeoutException`, `httpx._exceptions.NetworkError`
- **concept-callbacks**: Where are the user's registered callbacks run before a request is sent and after a response arrives?
  - expected: `httpx._client.Client._send_handling_redirects`, `httpx._client.AsyncClient._send_handling_redirects`
  - got: `docs/advanced/event-hooks.md`, `Requests Compatibility Guide > Event Hooks`, `Extensions`
- **concept-cli-download**: How does the command line tool save a response body to a file?
  - expected: `httpx._main.download_response`
  - got: `QuickStart > Streaming Responses`, `Changelog > 0.10.0 (December 29th, 2019) > Fixed`, `httpx._main.main`

## Misses: hybrid + rerank (8 of 76)

- **named-timeout-constructor**: What arguments does the Timeout constructor accept?
  - expected: `httpx._config.Timeout.__init__`, `httpx._config.Timeout`
  - got: `Fine tuning the configuration`, `httpx._client.BaseClient.build_request`, `tests.test_config.test_timeout_repr`
- **concept-digest-hash**: How is the response hash for digest authentication computed?
  - expected: `httpx._auth.DigestAuth._build_auth_header`
  - got: `Digest authentication`, `tests.client.test_auth.test_digest_auth`, `tests.client.test_auth.DigestApp.challenge_send`
- **concept-gzip**: How are gzip compressed response bodies decompressed?
  - expected: `httpx._decoders.GZipDecoder`, `httpx._decoders.GZipDecoder.decode`
  - got: `tests.test_decoders.test_gzip`, `tests.test_decoders.test_zlib`, `tests.test_decoders.test_deflate`
- **concept-multiple-encodings**: What happens when a response was compressed with several encodings one after another?
  - expected: `httpx._decoders.MultiDecoder`, `httpx._decoders.MultiDecoder.decode`, `httpx._models.Response._get_content_decoder`
  - got: `Changelog > 0.25.1 (3rd November, 2023) > Fixed`, `tests.test_decoders.test_zlib`, `docs/advanced/text-encodings.md`
- **concept-tls-verification**: Where is TLS certificate verification configured for outgoing connections?
  - expected: `httpx._config.create_ssl_context`
  - got: `Changelog > 0.21.0 (15th November, 2021) > Added`, `Changelog > 0.6.8 (July 25, 2019)`, `Configuring client instances`
- **concept-exception-translation**: How are errors from the underlying networking library turned into this library's own exception types?
  - expected: `httpx._transports.default.map_httpcore_exceptions`, `httpx._transports.default._load_httpcore_exceptions`
  - got: `httpx._exceptions.NetworkError`, `httpx._exceptions.ReadError`, `httpx._exceptions.WriteError`
- **concept-mask-secrets**: Where are credentials hidden when headers are printed or logged?
  - expected: `httpx._models._obfuscate_sensitive_headers`, `httpx._models.Headers.__repr__`
  - got: `Changelog > 0.7.5 (October 10, 2019) > Fixed`, `Changelog > 0.12.0 (March 9th, 2020) > Fixed`, `tests.client.test_auth.test_auth_hidden_header`
- **concept-cli-download**: How does the command line tool save a response body to a file?
  - expected: `httpx._main.download_response`
  - got: `QuickStart > Streaming Responses`, `Changelog > 0.12.0 (March 9th, 2020) > Added`, `httpx._models.Response.close`

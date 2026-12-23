# Dependency graph accuracy: httpx

- Repository: https://github.com/encode/httpx
- Commit: `26d48e0634e6ee9cdc0533996db289ce4b430177`
- Trace: 1285 pieces of code ran, 3796 distinct calls
- Tests run: the whole suite: 1,418 tests, of which 1 failed and 1 was skipped
- Date: 2026-11-28

The graph built by reading the code, compared with a trace of the project's own
tests: which function really called which. **Recall** is the share of the calls
seen that the graph has. **Precision** is asked only of call sites the tests ran:
a claimed call is *confirmed* if it was seen, *contradicted* if its line ran and the
call went elsewhere. Where it went to the method a subclass has in place of the one
named, the claim was true to the code and is counted as neither.

An edge of confidence *override* says less than the others: that the call may run
this method, when the value is of this subclass. Its precision is the share of those
possibilities that the tests happened to exercise.

## Recall

| Calls seen | In the graph | Recall |
|---:|---:|---:|
| 1728 | 1629 | 94.3% |
| 504 made outside the tests | 425 | 84.3% |

Found through an edge of confidence: exact 282, import 1281, override 31, name 35.
Left out: 1280 calls nobody wrote as one (operators, properties,
other special methods, `keys` run by `dict(...)`, a metaclass run by a class
statement), and code of generators, which runs for whoever iterates. A function
calling itself is no dependency and no call here. A call that went through a
decorator's wrapper counts as the call to what was decorated.

## Precision

| Confidence | Call edges | Confirmed | Contradicted | Precision | Ran in a subclass | Line not run | Not observable |
|---|---:|---:|---:|---:|---:|---:|---:|
| exact | 400 | 327 | 12 | 96.5% | 0 | 1 | 60 |
| import | 1667 | 1640 | 3 | 99.8% | 7 | 12 | 5 |
| override | 59 | 41 | 11 | 78.8% | 0 | 0 | 7 |
| name | 50 | 48 | 2 | 96.0% | 0 | 0 | 0 |

## Calls seen that the graph does not have (99)

61 of them were made by code outside the tests to something
a test defined: a callback or a stand-in object handed to it. The graph leaves those
out on purpose, since that code does not depend on its tests.

- `httpx._auth.FunctionAuth.auth_flow` called `tests.client.test_auth.test_custom_auth.auth` (httpx/_auth.py:123)
- `httpx._auth.DigestAuth._build_auth_header` called `tests.test_auth.test_digest_auth_rfc_7616_md5.mock_get_client_nonce` (httpx/_auth.py:271)
- `httpx._auth.DigestAuth._build_auth_header` called `tests.test_auth.test_digest_auth_rfc_7616_sha_256.mock_get_client_nonce` (httpx/_auth.py:271)
- `httpx._client.BoundAsyncStream.aclose` called `tests.client.test_async_client.test_cancellation_during_stream.response_with_cancel_during_stream.CancelledStream.aclose` (httpx/_client.py:182)
- `httpx._client.Client._send_handling_redirects` called `tests.client.test_event_hooks.test_event_hooks.on_request` (httpx/_client.py:977)
- `httpx._client.Client._send_handling_redirects` called `tests.client.test_event_hooks.test_event_hooks_with_redirect.on_request` (httpx/_client.py:977)
- `httpx._client.Client._send_handling_redirects` called `tests.client.test_event_hooks.test_event_hooks.on_response` (httpx/_client.py:982)
- `httpx._client.Client._send_handling_redirects` called `tests.client.test_event_hooks.test_event_hooks_raising_exception.raise_on_4xx_5xx` (httpx/_client.py:982)
- `httpx._client.Client._send_handling_redirects` called `tests.client.test_event_hooks.test_event_hooks_with_redirect.on_response` (httpx/_client.py:982)
- `httpx._client.Client._send_single_request` called `tests.client.test_redirects.ConsumeBodyTransport.handle_request` (httpx/_client.py:1014)
- `httpx._client.AsyncClient._send_handling_redirects` called `tests.client.test_event_hooks.test_async_event_hooks.on_request` (httpx/_client.py:1692)
- `httpx._client.AsyncClient._send_handling_redirects` called `tests.client.test_event_hooks.test_async_event_hooks_with_redirect.on_request` (httpx/_client.py:1692)
- `httpx._client.AsyncClient._send_handling_redirects` called `tests.client.test_event_hooks.test_async_event_hooks.on_response` (httpx/_client.py:1697)
- `httpx._client.AsyncClient._send_handling_redirects` called `tests.client.test_event_hooks.test_async_event_hooks_raising_exception.raise_on_4xx_5xx` (httpx/_client.py:1697)
- `httpx._client.AsyncClient._send_handling_redirects` called `tests.client.test_event_hooks.test_async_event_hooks_with_redirect.on_response` (httpx/_client.py:1697)
- `httpx._client.AsyncClient._send_single_request` called `tests.client.test_auth.ConsumeBodyTransport.handle_async_request` (httpx/_client.py:1730)
- `httpx._content.AsyncIteratorByteStream.__aiter__` called `tests.test_content.test_async_bytesio_content.AsyncBytesIO.aread` (httpx/_content.py:85)
- `httpx._decoders.MultiDecoder.decode` called `httpx._decoders.BrotliDecoder.decode` (httpx/_decoders.py:218)
- `httpx._decoders.MultiDecoder.decode` called `httpx._decoders.DeflateDecoder.decode` (httpx/_decoders.py:218)
- `httpx._decoders.MultiDecoder.decode` called `httpx._decoders.GZipDecoder.decode` (httpx/_decoders.py:218)
- `httpx._decoders.MultiDecoder.decode` called `httpx._decoders.IdentityDecoder.decode` (httpx/_decoders.py:218)
- `httpx._decoders.MultiDecoder.flush` called `httpx._decoders.BrotliDecoder.decode` (httpx/_decoders.py:224)
- `httpx._decoders.MultiDecoder.flush` called `httpx._decoders.BrotliDecoder.flush` (httpx/_decoders.py:224)
- `httpx._decoders.MultiDecoder.flush` called `httpx._decoders.DeflateDecoder.decode` (httpx/_decoders.py:224)
- `httpx._decoders.MultiDecoder.flush` called `httpx._decoders.DeflateDecoder.flush` (httpx/_decoders.py:224)
- `httpx._decoders.MultiDecoder.flush` called `httpx._decoders.GZipDecoder.decode` (httpx/_decoders.py:224)
- `httpx._decoders.MultiDecoder.flush` called `httpx._decoders.GZipDecoder.flush` (httpx/_decoders.py:224)
- `httpx._decoders.MultiDecoder.flush` called `httpx._decoders.IdentityDecoder.decode` (httpx/_decoders.py:224)
- `httpx._decoders.MultiDecoder.flush` called `httpx._decoders.IdentityDecoder.flush` (httpx/_decoders.py:224)
- `httpx._models.Response.encoding` called `tests.client.test_client.autodetect` (httpx/_models.py:670)
- `httpx._models.Response.encoding` called `tests.models.test_responses.autodetect` (httpx/_models.py:670)
- `httpx._models.Response.encoding` called `tests.test_decoders.test_text_decoder_with_autodetect.autodetect` (httpx/_models.py:670)
- `httpx._models.Response._get_content_decoder` called `httpx._decoders.BrotliDecoder` (httpx/_models.py:711)
- `httpx._models.Response._get_content_decoder` called `httpx._decoders.DeflateDecoder` (httpx/_models.py:711)
- `httpx._models.Response._get_content_decoder` called `httpx._decoders.GZipDecoder` (httpx/_models.py:711)
- `httpx._models.Response._get_content_decoder` called `httpx._decoders.ZStandardDecoder` (httpx/_models.py:711)
- `httpx._multipart._format_form_param` called `httpx._multipart._format_form_param.replacer` (httpx/_multipart.py:41)
- `httpx._multipart.FileField.render_data` called `tests.test_multipart.test_multipart_encode_non_seekable_filelike.IteratorIO.read` (httpx/_multipart.py:214)
- `httpx._transports.asgi.ASGITransport.handle_async_request` called `tests.test_asgi.echo_body` (httpx/_transports/asgi.py:170)
- `httpx._transports.asgi.ASGITransport.handle_async_request` called `tests.test_asgi.echo_headers` (httpx/_transports/asgi.py:170)
- `httpx._transports.asgi.ASGITransport.handle_async_request` called `tests.test_asgi.echo_path` (httpx/_transports/asgi.py:170)
- `httpx._transports.asgi.ASGITransport.handle_async_request` called `tests.test_asgi.echo_raw_path` (httpx/_transports/asgi.py:170)
- `httpx._transports.asgi.ASGITransport.handle_async_request` called `tests.test_asgi.hello_world` (httpx/_transports/asgi.py:170)
- `httpx._transports.asgi.ASGITransport.handle_async_request` called `tests.test_asgi.raise_exc` (httpx/_transports/asgi.py:170)
- `httpx._transports.asgi.ASGITransport.handle_async_request` called `tests.test_asgi.raise_exc_after_response` (httpx/_transports/asgi.py:170)
- `httpx._transports.base.BaseTransport.__exit__` called `tests.client.test_client.test_context_managed_transport.Transport.close` (httpx/_transports/base.py:24)
- `httpx._transports.base.BaseTransport.__exit__` called `tests.client.test_client.test_context_managed_transport_and_mount.Transport.close` (httpx/_transports/base.py:24)
- `httpx._transports.base.AsyncBaseTransport.__aexit__` called `tests.client.test_async_client.test_context_managed_transport.Transport.aclose` (httpx/_transports/base.py:75)
- `httpx._transports.base.AsyncBaseTransport.__aexit__` called `tests.client.test_async_client.test_context_managed_transport_and_mount.Transport.aclose` (httpx/_transports/base.py:75)
- `httpx._transports.default.map_httpcore_exceptions` called `httpx._exceptions.RequestError` (httpx/_transports/default.py:118)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_client.echo_raw_headers` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_client.hello_world` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_client.mounted` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_client.test_client_decode_text_using_autodetect.cp1252_but_no_content_type` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_client.test_client_decode_text_using_explicit_encoding.cp1252_but_no_content_type` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_client.unmounted` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_cookies.get_and_set_cookies` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_event_hooks.app` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_headers.echo_headers` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_headers.echo_repeated_headers_items` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_headers.echo_repeated_headers_multi_items` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_queryparams.hello_world` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_redirects.cookie_sessions` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.client.test_redirects.redirects` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.test_auth.set_cookies` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_request` called `tests.test_multipart.echo_request_content` (httpx/_transports/mock.py:24)
- `httpx._transports.mock.MockTransport.handle_async_request` called `tests.client.test_async_client.hello_world` (httpx/_transports/mock.py:34)
- `httpx._transports.mock.MockTransport.handle_async_request` called `tests.client.test_async_client.mounted` (httpx/_transports/mock.py:34)
- `httpx._transports.mock.MockTransport.handle_async_request` called `tests.client.test_async_client.test_cancellation_during_stream.response_with_cancel_during_stream` (httpx/_transports/mock.py:34)
- `httpx._transports.mock.MockTransport.handle_async_request` called `tests.client.test_async_client.unmounted` (httpx/_transports/mock.py:34)
- `httpx._transports.mock.MockTransport.handle_async_request` called `tests.client.test_event_hooks.app` (httpx/_transports/mock.py:34)
- `httpx._transports.mock.MockTransport.handle_async_request` called `tests.client.test_redirects.redirects` (httpx/_transports/mock.py:34)
- `httpx._transports.mock.MockTransport.handle_async_request` called `tests.client.test_async_client.test_async_mock_transport.hello_world` (httpx/_transports/mock.py:41)
- `httpx._transports.wsgi.WSGITransport.handle_request` called `tests.test_wsgi.echo_body` (httpx/_transports/wsgi.py:134)
- `httpx._transports.wsgi.WSGITransport.handle_request` called `tests.test_wsgi.echo_body_with_response_stream` (httpx/_transports/wsgi.py:134)
- `httpx._transports.wsgi.WSGITransport.handle_request` called `tests.test_wsgi.log_to_wsgi_log_buffer` (httpx/_transports/wsgi.py:134)
- `httpx._transports.wsgi.WSGITransport.handle_request` called `tests.test_wsgi.raise_exc` (httpx/_transports/wsgi.py:134)
- `httpx._transports.wsgi.WSGITransport.handle_request` called `tests.test_wsgi.test_wsgi_server_port.app` (httpx/_transports/wsgi.py:134)
- `httpx._transports.wsgi.WSGITransport.handle_request` called `tests.test_wsgi.test_wsgi_server_protocol.app` (httpx/_transports/wsgi.py:134)
- `tests.client.test_proxies.test_proxies_environ` called `httpx._client.AsyncClient` (tests/client/test_proxies.py:230)
- `tests.client.test_proxies.test_proxies_environ` called `httpx._client.Client` (tests/client/test_proxies.py:230)
- `tests.client.test_proxies.test_proxies_environ` called `httpx._client.AsyncClient._transport_for_url` (tests/client/test_proxies.py:231)
- `tests.client.test_redirects.ConsumeBodyTransport.handle_request` called `tests.client.test_redirects.redirects` (tests/client/test_redirects.py:349)
- `tests.models.test_url.test_ipv6_url_copy_with_host` called `httpx._urls.URL.copy_with` (tests/models/test_url.py:859)
- `tests.test_asgi.hello_world` called `httpx._transports.asgi.ASGITransport.handle_async_request.send` (tests/test_asgi.py:14)
- `tests.test_asgi.echo_path` called `httpx._transports.asgi.ASGITransport.handle_async_request.send` (tests/test_asgi.py:22)
- `tests.test_asgi.echo_raw_path` called `httpx._transports.asgi.ASGITransport.handle_async_request.send` (tests/test_asgi.py:31)
- `tests.test_asgi.echo_body` called `httpx._transports.asgi.ASGITransport.handle_async_request.send` (tests/test_asgi.py:39)
- `tests.test_asgi.echo_body` called `httpx._transports.asgi.ASGITransport.handle_async_request.receive` (tests/test_asgi.py:42)
- `tests.test_asgi.echo_headers` called `httpx._transports.asgi.ASGITransport.handle_async_request.send` (tests/test_asgi.py:55)
- `tests.test_asgi.raise_exc_after_response` called `httpx._transports.asgi.ASGITransport.handle_async_request.send` (tests/test_asgi.py:69)
- `tests.test_asgi.test_asgi_urlencoded_path` called `httpx._urls.URL.copy_with` (tests/test_asgi.py:107)
- `tests.test_asgi.test_asgi_raw_path` called `httpx._urls.URL.copy_with` (tests/test_asgi.py:118)
- `tests.test_asgi.test_asgi_disconnect_after_response_complete.read_body` called `httpx._transports.asgi.ASGITransport.handle_async_request.receive` (tests/test_asgi.py:198)
- `tests.test_asgi.test_asgi_disconnect_after_response_complete.read_body` called `httpx._transports.asgi.ASGITransport.handle_async_request.send` (tests/test_asgi.py:201)
- `tests.test_wsgi.echo_body` called `httpx._transports.wsgi.WSGITransport.handle_request.start_response` (tests/test_wsgi.py:43)
- `tests.test_wsgi.echo_body_with_response_stream` called `httpx._transports.wsgi.WSGITransport.handle_request.start_response` (tests/test_wsgi.py:55)
- `tests.test_wsgi.raise_exc` called `httpx._transports.wsgi.WSGITransport.handle_request.start_response` (tests/test_wsgi.py:83)
- `tests.test_wsgi.test_wsgi_server_protocol.app` called `httpx._transports.wsgi.WSGITransport.handle_request.start_response` (tests/test_wsgi.py:194)

## Claimed calls that were contradicted (28)

- exact: `httpx._status_codes.codes.get_reason_phrase` to `httpx._status_codes.codes` (httpx/_status_codes.py:41)
- exact: `tests.client.test_async_client.test_cannot_stream_sync_request` to `tests.client.test_async_client.test_cannot_stream_sync_request.hello_world` (tests/client/test_async_client.py:111)
- exact: `tests.client.test_client.test_cannot_stream_async_request` to `tests.client.test_client.test_cannot_stream_async_request.hello_world` (tests/client/test_client.py:131)
- exact: `tests.conftest.TestServer.serve` to `tests.conftest.TestServer.watch_restarts` (tests/conftest.py:241)
- exact: `tests.models.test_requests.test_generator_with_transfer_encoding_header` to `tests.models.test_requests.test_generator_with_transfer_encoding_header.content` (tests/models/test_requests.py:37)
- exact: `tests.models.test_requests.test_generator_with_content_length_header` to `tests.models.test_requests.test_generator_with_content_length_header.content` (tests/models/test_requests.py:47)
- exact: `tests.models.test_requests.test_cannot_access_streaming_content_without_read` to `tests.models.test_requests.test_cannot_access_streaming_content_without_read.streaming_body` (tests/models/test_requests.py:106)
- exact: `tests.models.test_requests.test_transfer_encoding_header` to `tests.models.test_requests.test_transfer_encoding_header.streaming_body` (tests/models/test_requests.py:115)
- exact: `tests.models.test_requests.test_ignore_transfer_encoding_header_if_content_length_exists` to `tests.models.test_requests.test_ignore_transfer_encoding_header_if_content_length_exists.streaming_body` (tests/models/test_requests.py:131)
- exact: `tests.models.test_requests.test_override_content_length_header` to `tests.models.test_requests.test_override_content_length_header.streaming_body` (tests/models/test_requests.py:157)
- exact: `tests.models.test_responses.test_generator_with_transfer_encoding_header` to `tests.models.test_responses.test_generator_with_transfer_encoding_header.content` (tests/models/test_responses.py:945)
- exact: `tests.models.test_responses.test_generator_with_content_length_header` to `tests.models.test_responses.test_generator_with_content_length_header.content` (tests/models/test_responses.py:954)
- import: `httpx._transports.asgi.ASGITransport.handle_async_request` to `httpx._types.AsyncByteStream.__aiter__` (httpx/_transports/asgi.py:122)
- import: `tests.client.test_auth.test_auth_invalid_type` to `httpx._client.AsyncClient.get` (tests/client/test_auth.py:350)
- import: `tests.test_status_codes.test_status_code_value_lookup` to `httpx._status_codes.codes` (tests/test_status_codes.py:11)
- name: `httpx._client.Client._send_single_request` to `httpx._models.Cookies._CookieCompatResponse.info` (httpx/_client.py:1025)
- name: `httpx._client.AsyncClient._send_single_request` to `httpx._models.Cookies._CookieCompatResponse.info` (httpx/_client.py:1740)
- override: `httpx._models.Response.close` to `httpx._transports.default.ResponseStream.close` (httpx/_models.py:972)
- override: `httpx._models.Response.close` to `httpx._transports.wsgi.WSGIByteStream.close` (httpx/_models.py:972)
- override: `httpx._models.Response.aiter_bytes` to `httpx._decoders.DeflateDecoder.decode` (httpx/_models.py:998)
- override: `httpx._models.Response.aiter_bytes` to `httpx._decoders.MultiDecoder.decode` (httpx/_models.py:998)
- override: `httpx._models.Response.aiter_bytes` to `httpx._decoders.ZStandardDecoder.decode` (httpx/_models.py:998)
- override: `httpx._models.Response.aiter_bytes` to `httpx._decoders.DeflateDecoder.flush` (httpx/_models.py:1001)
- override: `httpx._models.Response.aiter_bytes` to `httpx._decoders.MultiDecoder.flush` (httpx/_models.py:1001)
- override: `httpx._models.Response.aiter_bytes` to `httpx._decoders.ZStandardDecoder.flush` (httpx/_models.py:1001)
- override: `httpx._models.Response.aclose` to `httpx._transports.default.AsyncResponseStream.aclose` (httpx/_models.py:1076)
- override: `httpx._transports.base.BaseTransport.__exit__` to `httpx._transports.default.HTTPTransport.close` (httpx/_transports/base.py:24)
- override: `httpx._transports.base.AsyncBaseTransport.__aexit__` to `httpx._transports.default.AsyncHTTPTransport.aclose` (httpx/_transports/base.py:75)

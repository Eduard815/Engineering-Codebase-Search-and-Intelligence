from pathlib import Path

from tests.graph_support import resolve_directory, resolve_sources


def edges(sources: dict[str, str]) -> set[tuple[str, str, str, str]]:
    return resolve_sources(sources).described()


# --- the sample repository: dependents we know are there ---------------------------


def test_known_dependents_of_the_sample_repository_are_found(sample_repo: Path) -> None:
    found = resolve_directory(sample_repo).described()

    expected = {
        # a call through `from .pricing import calculate_price`
        (
            "shop.services.payment.PaymentService.charge",
            "call",
            "shop.services.pricing.calculate_price",
            "import",
        ),
        # a call inside the same module
        (
            "shop.services.pricing.calculate_price",
            "call",
            "shop.services.pricing.apply_discount",
            "exact",
        ),
        # a re-export in the package's __init__
        ("shop", "import", "shop.services.pricing.calculate_price", "import"),
        ("shop", "import", "shop.services.payment.PaymentService", "import"),
        # a base class from another module, and a method inherited from it
        (
            "shop.services.payment.PaymentService",
            "inherit",
            "shop.services.base.BaseService",
            "import",
        ),
        (
            "shop.services.payment.PaymentService.charge",
            "call",
            "shop.services.base.BaseService.audit",
            "import",
        ),
        # super().__init__()
        (
            "shop.services.payment.PaymentService.__init__",
            "call",
            "shop.services.base.BaseService.__init__",
            "import",
        ),
        # self.method() defined on the same class
        (
            "shop.auth.middleware.AuthMiddleware.process",
            "call",
            "shop.auth.middleware.AuthMiddleware._extract_token",
            "exact",
        ),
        (
            "shop.auth.middleware.AuthMiddleware.process",
            "call",
            "shop.auth.tokens.validate_access_token",
            "import",
        ),
        # creating an instance: the class and its constructor
        ("shop.api.checkout", "call", "shop.services.payment.PaymentService", "import"),
        ("shop.api.checkout", "call", "shop.services.payment.PaymentService.__init__", "import"),
        # a function-local import under an alias: `import create_access_token as issue`
        ("shop.api.refresh", "call", "shop.auth.tokens.create_access_token", "import"),
        # `config.SECRET_KEY.encode()`: depends on the constant
        ("shop.auth.tokens._sign", "use", "shop.config.SECRET_KEY", "import"),
        ("shop.auth.tokens.TokenExpiredError", "inherit", "shop.auth.tokens.TokenError", "exact"),
        ("shop.services.pricing", "import", "shop.config.TAX_RATE", "import"),
    }
    assert expected <= found, f"missing: {sorted(expected - found)}"


def test_calls_on_values_are_followed_through_what_the_code_says_they_are(
    sample_repo: Path,
) -> None:
    found = resolve_directory(sample_repo).described()

    # `self.gateway.submit(...)`: __init__ takes `gateway: "Gateway"` and keeps it.
    assert (
        "shop.services.payment.PaymentService.charge",
        "call",
        "shop.services.payment.Gateway.submit",
        "exact",
    ) in found
    # `service.charge(order)`: `service = PaymentService(...)` two lines above.
    assert (
        "shop.api.checkout",
        "call",
        "shop.services.payment.PaymentService.charge",
        "import",
    ) in found
    assert not any(confidence == "name" for _, _, _, confidence in found)


def test_nothing_points_outside_the_repository(sample_repo: Path) -> None:
    resolved = resolve_directory(sample_repo)
    ids = {s.id for s in resolved.symbols}

    assert all(e.source_id in ids and e.target_id in ids for e in resolved.edges)
    # hmac, time, logging, dataclasses are not part of it: no edges for them.
    assert not any(
        "hmac" in target or "logging" in target for _, _, target, _ in resolved.described()
    )


# --- imports ----------------------------------------------------------------


def test_relative_imports_at_every_level() -> None:
    found = edges(
        {
            "pkg/__init__.py": "",
            "pkg/util.py": "def helper(): ...\n",
            "pkg/sub/__init__.py": "from . import leaf\nfrom .. import util\n",
            "pkg/sub/leaf.py": """
                from ..util import helper
                from . import sibling
                from .sibling import thing as renamed

                def run():
                    helper()
                    sibling.thing()
                    renamed()
                """,
            "pkg/sub/sibling.py": "def thing(): ...\n",
        }
    )

    assert ("pkg.sub.leaf", "import", "pkg.util.helper", "import") in found
    assert ("pkg.sub.leaf", "import", "pkg.sub.sibling", "import") in found
    assert ("pkg.sub.leaf.run", "call", "pkg.util.helper", "import") in found
    assert ("pkg.sub.leaf.run", "call", "pkg.sub.sibling.thing", "import") in found
    assert ("pkg.sub", "import", "pkg.sub.leaf", "import") in found
    assert ("pkg.sub", "import", "pkg.util", "import") in found


def test_plain_import_binds_the_top_package_and_alias_binds_the_module() -> None:
    found = edges(
        {
            "pkg/__init__.py": "",
            "pkg/mod.py": "def f(): ...\n",
            "main.py": """
                import pkg.mod
                import pkg.mod as m

                def run():
                    pkg.mod.f()
                    m.f()
                """,
        }
    )

    calls = [edge for edge in found if edge[1] == "call"]
    assert calls == [("main.run", "call", "pkg.mod.f", "import")]
    assert ("main", "import", "pkg.mod", "import") in found


def test_names_are_followed_through_reexports_and_star_imports() -> None:
    found = edges(
        {
            "lib/__init__.py": "from ._api import *\nfrom ._client import Client as PublicClient\n",
            "lib/_api.py": "def get(): ...\n",
            "lib/_client.py": "class Client:\n    def send(self): ...\n",
            "app.py": """
                import lib
                from lib import get, PublicClient

                def run():
                    lib.get()
                    get()
                    PublicClient()
                """,
        }
    )

    assert ("app", "import", "lib._api.get", "import") in found
    assert ("app", "import", "lib._client.Client", "import") in found
    assert ("app.run", "call", "lib._api.get", "import") in found
    assert ("app.run", "call", "lib._client.Client", "import") in found


def test_a_local_definition_shadows_an_import() -> None:
    found = edges(
        {
            "other.py": "def helper(): ...\n",
            "main.py": """
                from other import helper

                def helper():
                    ...

                def run():
                    helper()
                """,
        }
    )

    assert ("main.run", "call", "main.helper", "exact") in found
    assert ("main.run", "call", "other.helper", "import") not in found


# --- classes -----------------------------------------------------------------


def test_self_cls_and_super_resolve_through_the_class_hierarchy() -> None:
    found = edges(
        {
            "base.py": """
                class Base:
                    def save(self): ...
                    def validate(self): ...
                """,
            "model.py": """
                from base import Base

                class Middle(Base):
                    def validate(self): ...

                class Model(Middle):
                    def save(self):
                        self.validate()
                        super().save()
                        self.own()

                    def own(self): ...

                    @classmethod
                    def build(cls):
                        return cls.make()

                    @classmethod
                    def make(cls): ...
                """,
        }
    )

    # The nearest definition wins: Middle.validate, not Base.validate.
    assert ("model.Model.save", "call", "model.Middle.validate", "exact") in found
    assert ("model.Model.save", "call", "base.Base.validate", "import") not in found
    # super().save() skips Model and Middle, and lands on Base.
    assert ("model.Model.save", "call", "base.Base.save", "import") in found
    assert ("model.Model.save", "call", "model.Model.own", "exact") in found
    assert ("model.Model.build", "call", "model.Model.make", "exact") in found


def test_class_body_names_are_not_visible_inside_methods() -> None:
    found = edges(
        {
            "mod.py": """
                def helper(): ...

                class C:
                    def helper(self): ...

                    def run(self):
                        helper()
                """,
        }
    )

    # A bare `helper()` inside a method is the module's function, not the method.
    assert ("mod.C.run", "call", "mod.helper", "exact") in found
    assert ("mod.C.run", "call", "mod.C.helper", "exact") not in found


def test_decorators_become_edges() -> None:
    found = edges(
        {
            "deco.py": "def cached(fn): ...\ndef route(path): ...\n",
            "app.py": """
                import deco
                from deco import cached

                @cached
                @deco.route("/x")
                def view(): ...
                """,
        }
    )

    assert ("app.view", "decorate", "deco.cached", "import") in found
    assert ("app.view", "decorate", "deco.route", "import") in found


# --- guesses -----------------------------------------------------------------


def test_a_method_name_shared_by_many_classes_is_not_guessed() -> None:
    classes = "\n".join(f"class C{n}:\n    def close(self): ...\n" for n in range(6))
    found = edges(
        {
            "many.py": classes,
            "few.py": "class Only:\n    def shutdown(self): ...\n",
            "main.py": """
                def run(thing):
                    thing.close()
                    thing.shutdown()
                """,
        }
    )

    assert ("main.run", "call", "few.Only.shutdown", "name") in found
    assert not any(target.endswith(".close") for _, _, target, _ in found)


def test_methods_of_builtin_types_are_not_guessed() -> None:
    found = edges(
        {
            "codec.py": "class Codec:\n    def encode(self): ...\n    def append(self): ...\n",
            "main.py": """
                def run(text, items):
                    text.encode()
                    items.append(1)
                """,
        }
    )

    # `text` is far more likely a str than a Codec.
    assert found == set()


def test_recursion_is_not_a_dependency() -> None:
    found = edges({"mod.py": "def walk(n):\n    return walk(n - 1)\n"})

    assert found == set()


def test_code_outside_the_tests_is_not_guessed_to_call_a_method_defined_in_a_test() -> None:
    found = edges(
        {
            "lib.py": """
                class Stream:
                    def drain(self): ...

                def finish(stream):
                    stream.drain()
                """,
            "tests/test_lib.py": """
                class FakeStream:
                    def drain(self): ...

                def test_finish(stream):
                    stream.drain()
                """,
        }
    )

    assert ("lib.finish", "call", "lib.Stream.drain", "name") in found
    assert ("lib.finish", "call", "test_lib.FakeStream.drain", "name") not in found
    # A test may mean either; its `stream` is taken for the class of that name.
    assert ("test_lib.test_finish", "call", "lib.Stream.drain", "name") in found
    assert ("test_lib.test_finish", "call", "test_lib.FakeStream.drain", "name") not in found


def test_methods_defined_in_tests_do_not_use_up_the_limit_for_other_code() -> None:
    fakes = "\n".join(f"class Fake{n}:\n    def drain(self): ...\n" for n in range(6))
    found = edges(
        {
            "lib.py": """
                class Stream:
                    def drain(self): ...

                def finish(stream):
                    stream.drain()
                """,
            "tests/test_lib.py": fakes + "\ndef test_finish(stream):\n    stream.drain()\n",
        }
    )

    # Seven methods share the name, too many to guess among; but only one is not in a test.
    assert ("lib.finish", "call", "lib.Stream.drain", "name") in found
    assert not any(
        source == "test_lib.test_finish" and kind == "call" for source, kind, _, _ in found
    )


# --- the type of the receiver ----------------------------------------------------

TWO_CLIENTS = """
    class Client:
        def send(self): ...
        def close(self): ...

    class AsyncClient:
        def send(self): ...
        def close(self): ...
    """


def calls(found: set[tuple[str, str, str, str]], source: str) -> set[tuple[str, str]]:
    return {
        (target, how) for caller, kind, target, how in found if caller == source and kind == "call"
    }


def test_an_annotated_parameter_says_whose_method_is_called() -> None:
    found = edges(
        {
            "clients.py": TWO_CLIENTS,
            "app.py": """
                from clients import AsyncClient, Client

                def run(client: Client):
                    client.send()

                async def arun(client: "AsyncClient | None" = None):
                    client.send()
                """,
        }
    )

    # Not both, as a guess by name would have it.
    assert calls(found, "app.run") == {("clients.Client.send", "import")}
    assert calls(found, "app.arun") == {("clients.AsyncClient.send", "import")}


def test_a_value_made_by_calling_a_class_is_an_instance_of_it() -> None:
    found = edges(
        {
            "clients.py": TWO_CLIENTS,
            "app.py": """
                import clients

                def run():
                    client = clients.Client()
                    client.send()

                def with_block():
                    with clients.AsyncClient() as client:
                        client.send()
                """,
        }
    )

    assert ("clients.Client.send", "import") in calls(found, "app.run")
    assert ("clients.AsyncClient.send", "import") not in calls(found, "app.run")
    assert ("clients.AsyncClient.send", "import") in calls(found, "app.with_block")
    assert ("clients.Client.send", "import") not in calls(found, "app.with_block")


def test_what_a_function_is_declared_to_return_is_followed() -> None:
    found = edges(
        {
            "clients.py": TWO_CLIENTS,
            "app.py": """
                from clients import Client

                def make() -> Client: ...

                def run():
                    client = make()
                    client.close()
                """,
        }
    )

    assert ("clients.Client.close", "import") in calls(found, "app.run")
    assert not any(target == "clients.AsyncClient.close" for target, _ in calls(found, "app.run"))


def test_an_attribute_has_the_type_it_was_declared_or_given() -> None:
    found = edges(
        {
            "clients.py": TWO_CLIENTS,
            "app.py": """
                from clients import AsyncClient, Client

                class Declared:
                    client: Client

                    def run(self):
                        self.client.send()

                class Given:
                    def __init__(self, client: AsyncClient):
                        self._client = client

                    def run(self):
                        self._client.send()

                class Made(Given):
                    def __init__(self):
                        self.other = Client()

                    def run(self):
                        self.other.close()
                        self._client.close()
                """,
        }
    )

    assert calls(found, "app.Declared.run") == {("clients.Client.send", "import")}
    assert calls(found, "app.Given.run") == {("clients.AsyncClient.send", "import")}
    # The second attribute is set in the base class.
    assert calls(found, "app.Made.run") == {
        ("clients.Client.close", "import"),
        ("clients.AsyncClient.close", "import"),
    }


def test_a_property_passes_on_the_type_it_returns() -> None:
    found = edges(
        {
            "app.py": """
                class Request:
                    def read(self): ...

                class Response:
                    @property
                    def request(self) -> Request: ...

                class Stream:
                    def read(self): ...

                def body(response: Response):
                    return response.request.read()
                """,
        }
    )

    assert calls(found, "app.body") == {("app.Request.read", "exact")}


def test_a_method_inherited_by_the_declared_type_is_found_on_the_base() -> None:
    found = edges(
        {
            "app.py": """
                class Base:
                    def close(self): ...

                class Client(Base): ...

                class Unrelated:
                    def close(self): ...

                def stop(client: Client):
                    client.close()
                """,
        }
    )

    assert calls(found, "app.stop") == {("app.Base.close", "exact")}


def test_a_value_of_a_builtin_type_calls_nothing_in_the_repository() -> None:
    found = edges(
        {
            "app.py": """
                class Report:
                    def title(self): ...

                def heading(text: str):
                    return text.title()
                """,
        }
    )

    # A guess by name would have pointed at Report.title.
    assert calls(found, "app.heading") == set()


def test_a_type_that_says_nothing_leaves_the_call_a_guess() -> None:
    found = edges(
        {
            "app.py": """
                from typing import Any, TypeVar

                T = TypeVar("T")
                Either = "Client | str"

                class Client:
                    def send(self): ...

                def run(one: Any, two: T, three: Either, four: list[Client], five):
                    one.send()
                    two.send()
                    three.send()
                    five.send()
                """,
        }
    )

    assert calls(found, "app.run") == {("app.Client.send", "name")}


def test_a_value_awaited_or_one_of_two_is_read_as_well() -> None:
    found = edges(
        {
            "clients.py": TWO_CLIENTS,
            "app.py": """
                from clients import AsyncClient, Client

                async def make() -> AsyncClient: ...

                async def run(given: Client | None = None):
                    made = await make()
                    made.send()
                    client = given or Client()
                    client.close()
                    either = Client() if given else AsyncClient()
                    either.close()
                """,
        }
    )

    assert calls(found, "app.run") >= {
        ("clients.AsyncClient.send", "import"),
        ("clients.Client.close", "import"),
        ("clients.AsyncClient.close", "import"),
    }
    assert not any(how == "name" for _, how in calls(found, "app.run"))


def test_what_a_method_of_a_typed_value_returns_is_followed() -> None:
    found = edges(
        {
            "app.py": """
                class Response:
                    def read(self): ...

                class Request:
                    def read(self): ...

                class Client:
                    def get(self) -> Response: ...
                    def build(self) -> Request: ...

                def fetch(client: Client):
                    response = client.get()
                    return response.read()
                """,
        }
    )

    assert ("app.Response.read", "exact") in calls(found, "app.fetch")
    assert not any(target == "app.Request.read" for target, _ in calls(found, "app.fetch"))


def test_a_name_assigned_from_itself_keeps_its_type() -> None:
    found = edges(
        {
            "app.py": """
                class URL:
                    def merged(self) -> "URL": ...
                    def resolve(self): ...

                class Other:
                    def resolve(self): ...

                def follow(location):
                    url = URL(location)
                    url = url.merged()
                    return url.resolve()
                """,
        }
    )

    assert calls(found, "app.follow") == {
        ("app.URL", "exact"),
        ("app.URL.merged", "exact"),
        ("app.URL.resolve", "exact"),
    }


def test_a_type_known_only_in_part_keeps_the_guess_beside_it() -> None:
    found = edges(
        {
            "app.py": """
                class Client:
                    def send(self): ...

                class Sender:
                    def send(self): ...

                def run(sender, pair):
                    if sender is None:
                        sender = Client()
                    sender.send()

                def unpacked(pair):
                    sender = Client()
                    sender, _ = pair
                    sender.send()
                """,
        }
    )

    # Whoever calls `run` may pass anything, a Sender by the name of it; when they
    # pass nothing it is a Client.
    assert calls(found, "app.run") == {
        ("app.Client", "exact"),
        ("app.Client.send", "exact"),
        ("app.Sender.send", "name"),
    }
    assert ("app.Sender.send", "name") in calls(found, "app.unpacked")


def test_a_subclass_may_answer_a_call_made_on_its_base() -> None:
    found = edges(
        {
            "decoders.py": """
                class Decoder:
                    def decode(self, data): ...
                    def flush(self): ...

                class GZip(Decoder):
                    def decode(self, data): ...

                class Brotli(GZip):
                    def decode(self, data): ...

                class Unrelated:
                    def decode(self, data): ...
                """,
            "app.py": """
                from decoders import Decoder

                def read(decoder: Decoder, data):
                    decoder.decode(data)
                    decoder.flush()
                """,
            "tests/test_app.py": """
                from decoders import Decoder

                class Fake(Decoder):
                    def decode(self, data): ...

                def test_read(decoder: Decoder):
                    decoder.decode(b"")
                """,
        }
    )

    assert calls(found, "app.read") == {
        ("decoders.Decoder.decode", "import"),
        ("decoders.GZip.decode", "override"),
        ("decoders.Brotli.decode", "override"),
        ("decoders.Decoder.flush", "import"),  # nobody overrides flush
    }
    # A stand-in defined by a test is something only a test is said to call.
    assert ("test_app.Fake.decode", "override") in calls(found, "test_app.test_read")


def test_a_call_on_self_reaches_what_subclasses_define() -> None:
    found = edges(
        {
            "app.py": """
                class View:
                    def dispatch(self):
                        self.check()
                        return self.render()

                    def check(self): ...

                class Page(View):
                    def render(self): ...

                class Strict(Page):
                    def check(self): ...

                class Unrelated:
                    def render(self): ...
                """,
        }
    )

    # View leaves `render` to its subclasses; `check` it has, and Strict has its own.
    assert calls(found, "app.View.dispatch") == {
        ("app.View.check", "exact"),
        ("app.Strict.check", "override"),
        ("app.Page.render", "override"),
    }


def test_an_instance_of_a_class_from_another_package_calls_nothing_here() -> None:
    found = edges(
        {
            "app.py": """
                import copy

                import httpcore
                from ssl import SSLContext

                class Client:
                    def close(self): ...

                def pooled():
                    pool = httpcore.ConnectionPool()
                    pool.close()

                def secured(context: SSLContext):
                    context.close()

                def copied(thing):
                    other = copy.copy(thing)
                    other.close()
                """,
        }
    )

    assert calls(found, "app.pooled") == set()
    assert calls(found, "app.secured") == set()
    # What a function from elsewhere hands back may be anything, ours included.
    assert calls(found, "app.copied") == {("app.Client.close", "name")}


def test_a_declared_type_from_a_package_we_inherit_from_may_be_ours() -> None:
    found = edges(
        {
            "app.py": """
                from framework import Form

                class Signup(Form):
                    def save(self): ...

                def handle(form: Form):
                    form.save()
                """,
        }
    )

    assert calls(found, "app.handle") == {("app.Signup.save", "name")}


def test_a_call_on_something_imported_from_another_package_is_not_guessed() -> None:
    found = edges(
        {
            "app.py": """
                import json
                from unittest import mock

                from framework import request

                class Signer:
                    def loads(self, text): ...
                    def patch(self): ...
                    def save(self): ...

                def run(text):
                    json.loads(text)
                    mock.patch("app.Signer")
                    request.user.save()
                """,
        }
    )

    # Only the last may be ours: what an object from elsewhere carries is not known.
    assert calls(found, "app.run") == {("app.Signer.save", "name")}


def test_an_object_a_module_makes_once_is_known_wherever_it_is_imported() -> None:
    found = edges(
        {
            "registry.py": """
                class Registry:
                    def enroll(self, item): ...
                    def tag(self, function): ...

                class Cart:
                    def enroll(self, item): ...

                registry = Registry()
                """,
            "app.py": """
                from registry import registry

                @registry.tag
                def setup():
                    registry.enroll(1)

                def hidden(registry):
                    registry.enroll(2)
                """,
        }
    )

    assert ("app.setup", "decorate", "registry.Registry.tag", "import") in found
    assert calls(found, "app.setup") == {("registry.Registry.enroll", "import")}
    # A parameter of the same name is another thing altogether: all that is
    # known of it is what it is called.
    assert calls(found, "app.hidden") == {("registry.Registry.enroll", "name")}
    assert not any(source == "app.hidden" and kind == "use" for source, kind, _, _ in found)


def test_a_class_that_answers_for_any_name_leaves_the_call_a_guess() -> None:
    found = edges(
        {
            "app.py": """
                class Wrapper:
                    def cursor(self): ...

                class Proxy:
                    def __getattr__(self, name): ...

                def run():
                    connection = Proxy()
                    connection.cursor()
                """,
        }
    )

    assert ("app.Wrapper.cursor", "name") in calls(found, "app.run")


def test_a_generator_is_no_object_of_the_repository() -> None:
    found = edges(
        {
            "app.py": """
                import typing

                class Client:
                    def send(self, request): ...

                class Auth:
                    def flow(self) -> typing.Generator[int, int, None]: ...

                def run(auth: Auth):
                    flow = auth.flow()
                    flow.send(None)
                """,
        }
    )

    assert calls(found, "app.run") == {("app.Auth.flow", "exact")}


def test_an_attribute_set_on_the_class_itself_is_seen_by_its_instances() -> None:
    found = edges(
        {
            "app.py": """
                class Engine:
                    def render(self): ...

                class Other:
                    def render(self): ...

                class Case:
                    @classmethod
                    def prepare(cls):
                        cls.engine = Engine()

                    def run(self):
                        return self.engine.render()
                """,
        }
    )

    assert calls(found, "app.Case.run") == {("app.Engine.render", "exact")}


def test_of_several_methods_of_one_name_the_receiver_says_which() -> None:
    found = edges(
        {
            "app.py": """
                class Request:
                    def read(self): ...

                class Response:
                    def read(self): ...

                class SchemaEditor:
                    def read(self): ...

                def run(request, response, editor, thing, holder):
                    request.read()
                    holder._response.read()
                    editor.read()
                    thing.read()
                    make().read()
                """,
        }
    )

    # `thing` and the result of `make()` say nothing: no guess is better than three.
    assert calls(found, "app.run") == {
        ("app.Request.read", "name"),
        ("app.Response.read", "name"),
        ("app.SchemaEditor.read", "name"),
    }

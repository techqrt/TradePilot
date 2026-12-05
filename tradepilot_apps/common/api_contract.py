"""Renders the endpoint reference of `docs/api-contract.md` from the live OpenAPI schema and the views' permission
classes, so the document cannot drift from the code. `manage.py export_api_contract` rewrites the generated part of the
file; a test fails when the committed file is out of date."""

from drf_spectacular.generators import SchemaGenerator
from rest_framework.permissions import AllowAny, IsAuthenticated

from django.urls import get_resolver

from tradepilot_apps.accounts.permissions import IsAdminRole, IsManagerOrAdminRole

PREFIX = "api/v1/"
VERBS = ("get", "post", "put", "delete")
BEGIN = "<!-- BEGIN GENERATED: run `python manage.py export_api_contract` to refresh -->"
END = "<!-- END GENERATED -->"
ACCESS = {AllowAny: "Public (no token)", IsAuthenticated: "Any signed-in user", IsAdminRole: "ADMIN only", IsManagerOrAdminRole: "MANAGER or ADMIN"}
MAX_DEPTH = 6


def api_routes() -> dict[str, tuple[type, list[str]]]:
    """Every route under `api/v1/`: path -> (view class, the verbs it answers)."""
    found = {}

    def walk(patterns, prefix=""):
        for entry in patterns:
            if hasattr(entry, "url_patterns"):
                walk(entry.url_patterns, prefix + str(entry.pattern))
            elif (prefix + str(entry.pattern)).startswith(PREFIX):
                view = entry.callback.cls
                found[(prefix + str(entry.pattern))[len(PREFIX):]] = (view, [verb for verb in VERBS if hasattr(view, verb)])

    walk(get_resolver().url_patterns)
    return found


def build_schema() -> dict:
    return SchemaGenerator().get_schema(request=None, public=True)


class _Schemas:
    def __init__(self, document: dict) -> None:
        self.components = document.get("components", {}).get("schemas", {})

    def resolve(self, node: dict) -> dict:
        while "$ref" in node:
            node = self.components[node["$ref"].rsplit("/", 1)[1]]
        return node

    def merged(self, node: dict) -> dict:
        """A node with `allOf` folded into one (spectacular wraps enums and nullable refs that way)."""
        node = self.resolve(node)
        if "allOf" in node:
            base = {}
            for part in node["allOf"]:
                base.update(self.merged(part))
            return {**base, **{key: value for key, value in node.items() if key != "allOf"}}
        return node

    def type_of(self, node: dict) -> str:
        shape = self.merged(node)
        kind = shape.get("type", "object" if "properties" in shape else "any")
        if "enum" in shape:
            kind = f"{kind} enum"
        if kind == "array":
            kind = f"array of {self.type_of(shape.get('items', {}))}" if "properties" not in self.merged(shape.get("items", {})) else "array of object"
        if shape.get("format"):
            kind = f"{kind} ({shape['format']})"
        if shape.get("nullable"):
            kind += ", or null"
        return kind

    def rows(self, node: dict, path: str = "", required: bool = True, depth: int = 0) -> list[tuple[str, str, bool, str]]:
        """(path, type, required, note) for every property, nested objects and arrays of objects included."""
        shape = self.merged(node)
        out = []
        if shape.get("type") == "array":
            return self.rows(shape.get("items", {}), f"{path}[]", True, depth)
        for name, child in shape.get("properties", {}).items():
            child_shape = self.merged(child)
            is_required = name in shape.get("required", [])
            field = f"{path}.{name}" if path else name
            out.append((field, self.type_of(child), is_required, self.note(child_shape)))
            items = self.merged(child_shape.get("items", {})) if child_shape.get("type") == "array" else child_shape
            if depth < MAX_DEPTH and "properties" in items:
                out.extend(self.rows(child_shape, field, is_required, depth + 1))
        return out

    @staticmethod
    def note(shape: dict) -> str:
        parts = []
        if shape.get("enum"):
            parts.append("one of " + ", ".join(f"`{value}`" for value in shape["enum"] if value is not None))
        for key, label in (("minLength", "min length"), ("maxLength", "max length"), ("minimum", "min"), ("maximum", "max")):
            if shape.get(key) is not None:
                parts.append(f"{label} {shape[key]}")
        if shape.get("default") is not None:
            parts.append(f"default `{shape['default']}`")
        if shape.get("description"):
            parts.append(shape["description"].strip().replace("\n", " "))
        return "; ".join(parts)


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    if not rows:
        return []
    cells = lambda row: "| " + " | ".join(str(cell).replace("|", "\\|") for cell in row) + " |"  # noqa: E731
    return [cells(header), cells(["---"] * len(header)), *[cells(row) for row in rows], ""]


def _access(path: str, routes: dict) -> str:
    permissions = list(routes[path][0].permission_classes)
    return ACCESS.get(permissions[0], str(permissions[0].__name__)) if permissions else "Any signed-in user"


def _body_node(operation: dict) -> tuple[str, dict] | None:
    """(how the body is sent, its schema): JSON, or form data for a file upload."""
    content = operation.get("requestBody", {}).get("content", {})
    for media_type, label in (("application/json", "JSON"), ("multipart/form-data", "multipart form data")):
        if media_type in content:
            return label, content[media_type]["schema"]
    return None


def _operation_lines(path: str, method: str, operation: dict, schemas: _Schemas, routes: dict) -> list[str]:
    relative = path.split("/api/v1/", 1)[1]
    responses = operation.get("responses", {})
    success = next((code for code in responses if code.startswith("2")), "200")
    errors = ", ".join(code for code in responses if not code.startswith("2"))
    lines = [f"#### `{method.upper()} {path}`", "", f"**{operation.get('summary', '')}**", "",
             f"- Access: {_access(relative, routes)}", f"- Success: {success}. Other answers: {errors}.", ""]
    if operation.get("description"):
        lines += [operation["description"].strip(), ""]
    parameters = operation.get("parameters", [])
    lines += _table(
        ["Query parameter", "Type", "Required", "Notes"],
        [[f"`{p['name']}`", schemas.type_of(p.get("schema", {})), "yes" if p.get("required") else "no",
          "; ".join(part for part in (schemas.note(schemas.merged(p.get("schema", {}))), (p.get("description") or "").strip()) if part)] for p in parameters],
    )
    body = _body_node(operation)
    if body is not None:
        lines += [f"Request body ({body[0]}, snake_case):", ""]
        lines += _table(["Field", "Type", "Required", "Notes"],
                        [[f"`{f}`", t, "yes" if r else "no", n] for f, t, r, n in schemas.rows(body[1])])
    ok = responses.get(success, {}).get("content", {}).get("application/json", {}).get("schema")
    if ok is not None:
        data = schemas.merged(ok).get("properties", {}).get("data")
        trim = "; `values=` can trim fields" if method == "get" else ""
        lines += [f"Response `data` ({responses[success].get('description', '')}; camelCase{trim}):", ""]
        if data is not None:
            lines += _table(["Field", "Type", "Notes"], [[f"`{f}`", t, n] for f, t, _, n in schemas.rows(data)])
    return lines


def _enum_lines(schemas: _Schemas) -> list[str]:
    rows = [[f"`{name.removesuffix('Enum')}`", ", ".join(f"`{v}`" for v in schemas.components[name]["enum"] if v is not None)]
            for name in sorted(schemas.components) if name.endswith("Enum") and name != "NullEnum"]
    return _table(["Enum", "Values"], rows)


def render(document: dict | None = None) -> str:
    """The generated part of the contract: enums, then every endpoint grouped by tag."""
    document = document or build_schema()
    schemas = _Schemas(document)
    routes = api_routes()
    lines = ["### Enums (as they appear in requests and responses)", "",
             "An enum named after one endpoint lists only the values that endpoint accepts (for example `CreateActionStatus`, "
             "`UpdateActionStatusStatus`, and `VerificationStatus` for notes, the three a person may set).", "",
             *_enum_lines(schemas), "### Endpoints", ""]
    by_tag: dict[str, list[tuple[str, str, dict]]] = {}
    for path, operations in document["paths"].items():
        for method, operation in operations.items():
            by_tag.setdefault(operation.get("tags", ["other"])[0], []).append((path, method, operation))
    for tag in sorted(by_tag):
        lines += [f"### Group: {tag}", ""]
        for path, method, operation in by_tag[tag]:
            lines += _operation_lines(path, method, operation, schemas, routes)
    return "\n".join(lines).rstrip() + "\n"


def splice(existing: str, generated: str) -> str:
    """Puts `generated` between the markers of `existing`."""
    start, finish = existing.index(BEGIN), existing.index(END)
    return existing[: start + len(BEGIN)] + "\n\n" + generated + "\n" + existing[finish:]

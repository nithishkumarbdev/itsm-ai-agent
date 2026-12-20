"""Who may call what, checked from the SOURCE of every route (no database, no running server).

A new endpoint must be consciously classified: public, protected by the integration key, or behind the signed-in
dependency. This fails if one is added without that decision. The runtime behaviour is tested in tests/test_auth.py."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROUTES = ROOT / "app" / "api" / "routes"
PUBLIC = {("GET", "/health"), ("POST", "/auth/login")}
WRITE_METHODS = {"post", "put", "patch", "delete"}
READ_ONLY_POSTS = {("POST", "/knowledge/search")}  # a read that happens to be a POST


def _routers() -> dict[str, dict]:
    """module -> {prefix, router_dependencies, routes: [(METHOD, path, decorator keywords, function node)]}"""
    out = {}
    for path in sorted(ROUTES.glob("*.py")):
        if path.name == "__init__.py":
            continue
        tree = ast.parse(path.read_text())
        info = {"prefix": "", "dependencies": None, "routes": []}
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and getattr(node.value.func, "id", "") == "APIRouter":
                for kw in node.value.keywords:
                    if kw.arg == "prefix":
                        info["prefix"] = ast.literal_eval(kw.value)
                    if kw.arg == "dependencies":
                        info["dependencies"] = ast.unparse(kw.value)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                for deco in node.decorator_list:
                    if (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute) and getattr(deco.func.value, "id", "") == "router"
                            and deco.func.attr in {"get", "post", "put", "patch", "delete"}):
                        route_path = info["prefix"] + (ast.literal_eval(deco.args[0]) if deco.args else "")
                        keywords = {k.arg: ast.unparse(k.value) for k in deco.keywords}
                        info["routes"].append((deco.func.attr.upper(), route_path or "/", keywords, node))
        out[path.stem] = info
    return out


def _main_includes() -> dict[str, str | None]:
    """router module -> the `dependencies=` expression it is included with in main.py (or None)."""
    tree = ast.parse((ROOT / "app" / "main.py").read_text())
    signed_in = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "signed_in":
            signed_in = ast.unparse(node.value)
    included = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "include_router":
            module = node.args[0].value.id
            deps = next((k.value for k in node.keywords if k.arg == "dependencies"), None)
            included[module] = signed_in if (isinstance(deps, ast.Name) and deps.id == "signed_in") else (ast.unparse(deps) if deps else None)
    return included


def test_every_router_is_included_and_the_signed_in_dependency_requires_a_signed_in_user():
    included, routers = _main_includes(), _routers()
    assert set(included) == set(routers), f"routers not included in main.py: {set(routers) ^ set(included)}"
    assert included["tickets"] == included["knowledge"] == included["evaluation"] == "[Depends(require(Permission.VIEW))]"


def test_every_route_is_public_key_protected_or_behind_the_signed_in_dependency():
    included = _main_includes()
    unclassified = []
    for module, info in _routers().items():
        for method, path, keywords, node in info["routes"]:
            if (method, path) in PUBLIC:
                continue
            if module == "integrations":
                if "require_integration_key" not in (info["dependencies"] or ""):
                    unclassified.append(f"{method} {path}: integration router without the key dependency")
            elif module == "auth":  # logout and me depend on the session directly
                if "current_principal" not in ast.unparse(node.args):
                    unclassified.append(f"{method} {path}: no current_principal")
            elif included[module] is None:
                unclassified.append(f"{method} {path}: router '{module}' is included without any protection")
    assert not unclassified, "\n".join(unclassified)


def test_only_the_health_check_and_login_are_public():
    open_routes = []
    included = _main_includes()
    for module, info in _routers().items():
        for method, path, _kw, node in info["routes"]:
            protected = (module == "integrations" and "require_integration_key" in (info["dependencies"] or "")) \
                or included.get(module) or (module == "auth" and "current_principal" in ast.unparse(node.args))
            if not protected:
                open_routes.append((method, path))
    assert set(open_routes) == PUBLIC, f"unexpected public endpoints: {set(open_routes) - PUBLIC}"


def test_every_state_changing_route_declares_the_permission_it_needs():
    missing = []
    for module in ("tickets", "knowledge"):
        for method, path, keywords, _node in _routers()[module]["routes"]:
            if method.lower() in WRITE_METHODS and (method, path) not in READ_ONLY_POSTS:
                if "require(Permission." not in keywords.get("dependencies", ""):
                    missing.append(f"{method} {path}")
    assert not missing, f"writes without a declared permission: {missing}"


def test_changing_the_knowledge_base_is_administrator_only_and_working_tickets_is_not():
    for method, path, keywords, _node in _routers()["knowledge"]["routes"]:
        if method.lower() in WRITE_METHODS and (method, path) not in READ_ONLY_POSTS:
            assert "Permission.MANAGE_KNOWLEDGE" in keywords["dependencies"], f"{method} {path}"
    for method, path, keywords, _node in _routers()["tickets"]["routes"]:
        if method.lower() in WRITE_METHODS:
            assert "Permission.WORK_TICKETS" in keywords["dependencies"], f"{method} {path}"


def test_no_endpoint_takes_an_identity_or_a_role_from_the_client():
    forbidden = {"actor", "role", "user", "username", "user_id", "is_admin"}
    for module, info in _routers().items():
        for method, path, _kw, node in info["routes"]:
            if module == "auth" and path == "/auth/login":
                continue  # the login body carries the username being authenticated: that is the point
            names = {a.arg for a in node.args.args}
            assert not names & forbidden, f"{method} {path} accepts {names & forbidden} from the request"


def test_every_state_changing_request_needs_the_csrf_token_and_the_check_cannot_be_forgotten():
    deps = (ROOT / "app" / "security" / "deps.py").read_text()
    assert 'STATE_CHANGING = {"POST", "PUT", "PATCH", "DELETE"}' in deps
    body = deps[deps.index("def current_principal"):deps.index("def require")]
    assert "request.method in STATE_CHANGING" in body and "tokens.equal(" in body and "403" in body.replace("HTTP_403_FORBIDDEN", "403")
    # the check lives in the one dependency every protected route builds on, not in each route
    assert "def dependency(principal: Principal = Depends(current_principal))" in deps


def test_the_cookie_cannot_be_read_by_scripts_and_is_not_sent_cross_site():
    text = (ROOT / "app" / "api" / "routes" / "auth.py").read_text()
    options = text[text.index("def _cookie_options"):text.index("@router.post")]
    assert '"httponly": True' in options and '"samesite": "lax"' in options
    assert "settings.session_cookie_secure" in options  # Secure follows the deployment, never hard-coded off
    # no browser storage is USED for the session or the CSRF token (a comment saying so is fine)
    import re

    def code_only(text: str) -> str:
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
        return re.sub(r"//[^\n]*", "", text)

    source = "".join(code_only(p.read_text()) for p in (ROOT / "frontend" / "src").rglob("*.ts*") if ".test." not in p.name and "test" not in p.parts)
    assert not re.search(r"\b(local|session)Storage\b", source), "the session or CSRF token must not be kept in browser storage"


def test_cors_allows_one_origin_with_credentials_and_the_csrf_header():
    main = (ROOT / "app" / "main.py").read_text()
    cors = main[main.index("add_middleware"):main.index("app.include_router")]
    assert "allow_origins=[settings.frontend_origin]" in cors and '"*"' not in cors
    assert "allow_credentials=True" in cors and '"X-CSRF-Token"' in cors


def test_there_is_no_default_account_anywhere():
    for path in list((ROOT / "app").rglob("*.py")) + list((ROOT / "scripts").glob("*.py")) + list((ROOT / "migrations").rglob("*.py")):
        text = path.read_text().lower()
        assert "admin123" not in text and "changeme" not in text and "password123" not in text, path
    users_cli = (ROOT / "scripts" / "manage_users.py").read_text()
    assert "--password " not in users_cli.replace("--password-env", "") and "getpass" in users_cli

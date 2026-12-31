from queryview.validation import dashboard_params_dropped, dashboard_params_error, page_bounds


def test_dashboard_params_rules():
    assert dashboard_params_error(None) is None
    assert dashboard_params_error([{"name": "d", "kind": "dimension"}]) is None  # a checkbox: no options
    assert (
        dashboard_params_error([{"name": "t", "kind": "identifier", "options_query": "SELECT 1", "default": "none"}])
        is None
    )
    assert "kind" in (dashboard_params_error([{"name": "x", "kind": "nope", "options": ["a"]}]) or "")
    assert "default" in (dashboard_params_error([{"name": "x", "options": ["a"], "default": "a"}]) or "")
    assert "exactly one" in (dashboard_params_error([{"name": "x"}]) or "")  # a value param needs options
    # text: free input, an optional default string, never an option list
    assert dashboard_params_error([{"name": "t", "kind": "text"}]) is None
    assert dashboard_params_error([{"name": "t", "kind": "text", "default": "abc"}]) is None
    assert dashboard_params_error([{"name": "t", "kind": "text", "default": None}]) is None  # a blank `default:`
    assert "options" in (dashboard_params_error([{"name": "t", "kind": "text", "options": ["a"]}]) or "")
    assert "default" in (dashboard_params_error([{"name": "t", "kind": "text", "default": 3}]) or "")
    assert "name" in (dashboard_params_error([{"kind": "text"}]) or "")


def test_dashboard_params_selector_rules():
    """The selector rules a value/identifier param shares: a name and exactly
    one non-empty source of options."""
    assert dashboard_params_error([{"name": "env", "options": ["prod", "staging"]}]) is None
    assert dashboard_params_error("notalist") is not None
    assert dashboard_params_error(["not a mapping"]) is not None
    assert dashboard_params_error([{"options": ["a"]}]) is not None  # no name
    assert dashboard_params_error([{"name": "p", "options": ["a"], "options_query": "SELECT 1"}]) is not None
    assert dashboard_params_error([{"name": "p", "options_query": "  "}]) is not None
    assert dashboard_params_error([{"name": "p", "options": []}]) is not None
    assert dashboard_params_error([{"name": "p", "options": [{"a": "b"}]}]) is not None


def test_dashboard_params_rejects_an_unknown_key():
    spec = [{"name": "region", "options": ["eu"], "label": "Region"}]
    assert dashboard_params_error(spec) == "invalid params[0] 'region' unknown key 'label'"


def test_dashboard_params_rejects_a_name_declared_twice():
    twice = [{"name": "col", "kind": "text"}, {"name": "col", "kind": "identifier", "options": ["city"]}]
    assert dashboard_params_error(twice) == "invalid params[1] 'col' is declared twice"


def test_page_bounds():
    assert page_bounds(50, 10) == (50, 10)
    assert page_bounds(0, -5) == (100, 0)
    assert page_bounds(5000, "7") == (1000, 7)
    assert page_bounds(True, [1]) == (100, 0)


def test_dashboard_params_errors_name_the_param():
    def err(**entry):
        return dashboard_params_error([{"name": "region", **entry}])

    assert (
        err(kind="dropdown")
        == "invalid params[0] 'region' kind must be one of value, identifier, dimension, text, each"
    )
    assert err() == "invalid params[0] 'region' must declare exactly one of options or options_query"
    assert err(options=[]) == "invalid params[0] 'region' options must be a non-empty list"
    assert err(options=["a"], default="x") == "invalid params[0] 'region' default must be 'none' when given"
    assert err(kind="text", options=["a"]) == "invalid params[0] 'region' a text param takes no options"

    # A workspace param: a text, named workspace.<identifier>.
    def ws(name, **entry):
        return dashboard_params_error([{"name": name, **entry}])

    assert ws("workspace.w", kind="text") is None
    assert ws("workspace.w") == "invalid params[0] 'workspace.w' a workspace param must be kind text"
    assert ws("workspace.a-b", kind="text") == (
        "invalid params[0] 'workspace.a-b' a workspace param is named workspace.<letters, digits, _>"
    )
    assert ws("workspace.w", kind="text", readonly=True) is None
    assert ws("workspace.w", kind="text", readonly="yes") == (
        "invalid params[0] 'workspace.w' readonly must be true or false"
    )
    assert ws("note", kind="text", readonly=True) == "invalid params[0] 'note' only a workspace param can be readonly"
    # No usable name to show.
    assert dashboard_params_error([{"kind": "dropdown"}]) == "invalid params[0] name must be a non-empty string"


def test_dropped_names_every_entry_reading_leaves_out():
    params = [
        {"name": "a", "kind": "dropdown", "options": ["x"]},
        {"name": "ok", "options": ["x"]},
        {"name": "b", "options": []},
        {"name": "ok", "options": ["y"]},
        "nope",
    ]
    assert dashboard_params_dropped(params) == [
        "invalid params[0] 'a' kind must be one of value, identifier, dimension, text, each",
        "invalid params[2] 'b' options must be a non-empty list",
        "invalid params[3] 'ok' is declared twice",
        "invalid params[4] must be a mapping",
    ]


def test_dropped_is_silent_about_what_reading_keeps():
    # Saving refuses these, but reading keeps the selector: nothing to report.
    assert dashboard_params_dropped([{"name": "r", "options": ["a", "b"], "default": "x"}]) == []
    assert dashboard_params_dropped([{"name": "r", "options": ["a"]}, {"name": "d", "kind": "dimension"}]) == []
    assert dashboard_params_dropped(None) == [] and dashboard_params_dropped([]) == []
    assert dashboard_params_dropped("nope") == ["invalid params: must be a list of selector specs"]


def test_messages_cut_a_very_long_name():
    message = dashboard_params_error([{"name": "n" * 500, "kind": "x"}]) or ""
    assert len(message) < 200 and "n" * 40 in message


def test_an_each_param_is_a_list_with_no_default():
    assert dashboard_params_error([{"name": "region", "kind": "each", "options": ["eu"]}]) is None
    assert dashboard_params_error([{"name": "region", "kind": "each"}]) is not None
    with_default = [{"name": "region", "kind": "each", "options": ["eu"], "default": "none"}]
    assert "takes no default" in str(dashboard_params_error(with_default))


def test_an_each_param_is_checked_when_pushed():
    many = [{"name": "n", "kind": "each", "options": list(range(101))}]
    assert "no more than 100 options" in str(dashboard_params_error(many))
    used = [
        {"name": "region", "kind": "each", "options": ["eu"]},
        {"name": "city", "options_query": "SELECT city FROM t WHERE region = {region}"},
    ]
    assert "cannot use the each param region" in str(dashboard_params_error(used))


def test_a_param_may_name_a_connection():
    sel = {"name": "r", "options_query": "SELECT 1", "connection": "warehouse", "database": "reporting"}
    assert dashboard_params_error([sel]) is None
    assert dashboard_params_error([{"name": "r", "options": ["a"], "connection": "warehouse"}]) == (
        "invalid params[0] 'r' connection needs options_query"
    )
    for key in ("connection", "database"):
        assert dashboard_params_error([{**sel, key: ""}]) == f"invalid params[0] 'r' {key} must be a non-empty string"


def test_a_text_param_or_bare_dimension_naming_a_connection_needs_options_query():
    for entry in ({"name": "t", "kind": "text"}, {"name": "t", "kind": "dimension"}):
        for key in ("connection", "database"):
            assert dashboard_params_error([{**entry, key: "warehouse"}]) == (
                f"invalid params[0] 't' {key} needs options_query"
            )


def test_the_old_options_sql_key_is_refused_by_name():
    old = [{"name": "col", "kind": "dimension", "options_sql": "SELECT name FROM cols"}]
    assert dashboard_params_error(old) == "invalid params[0] options_sql is now options_query"


# req: dashboard, search, declared, checked
def test_a_search_param_needs_a_value_kind_and_a_query_reading_the_text():
    def err(**entry):
        return dashboard_params_error([{"name": "record", "search": True, **entry}])

    sql = "SELECT id FROM t WHERE name LIKE {search_text}"
    needs = "invalid params[0] 'record' search needs kind value and an options_query with {search_text}"
    assert err(options_query=sql) is None
    assert err(options_query=sql, default="none") is None
    assert err(options_query="SELECT id FROM t") == needs
    assert err(options=["a"]) == needs
    assert err(kind="identifier", options_query=sql) == needs
    assert err(search="yes", options_query=sql) == "invalid params[0] 'record' search must be true or false"
    taken = [{"name": "record", "search": True, "options_query": sql}, {"name": "search_text", "kind": "text"}]
    assert "no param can have that name" in (dashboard_params_error(taken) or "")
    assert dashboard_params_error(taken[1:]) is None

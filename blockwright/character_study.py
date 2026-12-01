"""Консервативное сокращение ввода и нормализации символьной строки."""

from typing import Any

from . import model as M


def length_initializer(b: Any, declaration: Any) -> tuple[Any, Any] | None:
    declarators = declaration.children_by_field_name("declarator")
    if (
        b.raw(declaration.child_by_field_name("type")) != "int"
        or len(declaration.named_children) != 2
        or len(declarators) != 1
        or declarators[0].type != "init_declarator"
    ):
        return None
    target = declarators[0].child_by_field_name("declarator")
    value = b._unwrap(declarators[0].child_by_field_name("value"))
    if target is None or target.type != "identifier" or value is None:
        return None
    return target, value


def line_protocol(r: Any, position: int) -> tuple[int, str, list[M.Simple]] | None:
    """Распознаём ввод строки и, при наличии, известный протокол её обработки."""
    b = r.b
    nodes = r.nodes[position : position + 4]
    read = nodes[0]
    if not r.macro_free(read):
        return None
    if read.type != "if_statement" or not r.error_exit(read, set(), numeric_exit=True):
        return None
    call = r.negated(r.condition(read))
    if call is None or call.type != "call_expression":
        return None
    function = call.child_by_field_name("function")
    if function is None or function.type != "field_expression":
        return None
    owner = function.child_by_field_name("argument")
    if not any(b._name(owner, stream) for stream in ("cin", "wcin")):
        return None
    stream = b.raw(owner)
    args = r.member(call, stream, "getline")
    if args is None or len(args) != 2 or args[0].type != "identifier":
        return None
    name = b.raw(args[0])
    if not r.character_buffer(name):
        return None
    declaration, buffer = r.declarations[name]
    wide = b._name(owner, "wcin")
    expected_type = "wchar_t" if wide else "char"
    if (
        declaration >= position
        or b.raw(buffer.child_by_field_name("type")) != expected_type
    ):
        return None
    # Указатель/ссылка на буфер не должен обходить распознаваемый протокол.
    if any(
        child.type in {"pointer_expression", "reference_declarator"}
        and name in b.raw(node)
        for node in r.nodes[:position]
        for child in r.walk(node)
    ):
        return None
    bound = args[1]
    length = nodes[1] if len(nodes) > 1 and r.macro_free(nodes[1]) else None
    if (
        bound.type == "sizeof_expression"
        and length is not None
        and length.type == "declaration"
    ):
        operand = b._unwrap(bound.child_by_field_name("value"))
        initializer = length_initializer(b, length)
        if (
            wide
            or operand is None
            or operand.type != "identifier"
            or b.raw(operand) != name
            or initializer is None
        ):
            return None
        target, value = initializer
        if value.type != "call_expression" or not b._name(
            value.child_by_field_name("function"), "strlen"
        ):
            return None
        values = b.call_args(value)
        if (
            len(values) != 1
            or values[0].type != "identifier"
            or b.raw(values[0]) != name
        ):
            return None
        return (
            position + 2,
            name,
            [M.Simple(M.PROCESS, f"{b.raw(target)} = {b.raw(value)}")],
        )

    if bound.type != "number_literal":
        return None
    capacity = b.raw(bound)
    size = next(
        (
            b.raw(decl.child_by_field_name("size"))
            for decl in buffer.children_by_field_name("declarator")
            if decl.type == "array_declarator"
            and b.raw(decl.child_by_field_name("declarator")) == name
        ),
        "",
    )
    if (
        capacity.startswith("0")
        or len(capacity) > 5
        or not capacity.isdecimal()
        or not 1 <= int(capacity) <= 32767
        or size.startswith("0")
        or len(size) > 10
        or not size.isdecimal()
        or int(size) < int(capacity)
    ):
        return None
    if length is not None:
        protocol = line_processing(r, position, name, stream, nodes[1:])
        if protocol is not None:
            return protocol
    return position + 1, name, []


def line_processing(
    r: Any, position: int, name: str, stream: str, nodes: list[Any]
) -> tuple[int, str, list[M.Simple]] | None:
    b = r.b
    length = nodes[0]
    if length.type == "declaration":
        initializer = length_initializer(b, length)
        if initializer is None:
            return None
        target, value = initializer
        if b.op_of(value) != "-":
            return None
        count, correction = b.sides(value)
        if (
            r.member(count, stream, "gcount") != []
            or r.member(r.negated(correction), stream, "eof") != []
        ):
            return None
        return (
            position + 2,
            name,
            [M.Simple(M.PROCESS, f"{b.raw(target)} = {b.raw(value)}")],
        )

    if len(nodes) != 3 or not all(r.macro_free(node) for node in nodes[1:]):
        return None
    correction, loop = nodes[1:]
    assignment = b._expr(length)
    if (
        assignment is None
        or assignment.type != "assignment_expression"
        or b.op_of(assignment) != "="
    ):
        return None
    target = assignment.child_by_field_name("left")
    if (
        not r.scalar(target)
        or r.member(assignment.child_by_field_name("right"), stream, "gcount") != []
    ):
        return None
    count = b.raw(target)
    declaration = r.declarations.get(count)
    # Сужение gcount() меняет длину и границы обработки строки.
    if (
        declaration is None
        or b.raw(declaration[1].child_by_field_name("type")) != "int"
    ):
        return None
    if (
        correction.type != "if_statement"
        or correction.child_by_field_name("alternative") is not None
        or r.member(r.negated(r.condition(correction)), stream, "eof") != []
    ):
        return None
    statements = b._statements(correction.child_by_field_name("consequence"))
    if (
        len(statements) != 1
        or b.raw(b._expr(statements[0])).replace(" ", "") != count + "--"
    ):
        return None
    if loop.type != "for_statement":
        return None
    index = r.local_index(loop.child_by_field_name("initializer"))
    condition = b._unwrap(loop.child_by_field_name("condition"))
    if (
        not index
        or index == count
        or not r.increment(loop.child_by_field_name("update"), index)
    ):
        return None
    if b.op_of(condition) != "<" or tuple(b.raw(x) for x in b.sides(condition)) != (
        index,
        count,
    ):
        return None
    body = b._statements(loop.child_by_field_name("body"))
    if len(body) != 2 or not r.error_exit(body[1], set(), numeric_exit=True):
        return None
    element = f"{name}[{index}]"
    lowering = b._expr(body[0])
    if (
        lowering is None
        or lowering.type != "assignment_expression"
        or b.op_of(lowering) != "="
    ):
        return None
    if "".join(b.raw(lowering.child_by_field_name("left")).split()) != element:
        return None
    transform = lowering.child_by_field_name("right")
    if transform.type != "call_expression" or not any(
        b._name(transform.child_by_field_name("function"), fn)
        for fn in ("towlower", "tolower")
    ):
        return None
    values = b.call_args(transform)
    if len(values) != 1 or "".join(b.raw(values[0]).split()) != element:
        return None

    def character_test(node: Any) -> bool:
        node = b._unwrap(node)
        op = b.op_of(node)
        if op in {"&&", "||"}:
            return all(character_test(side) for side in b.sides(node))
        if op not in {"==", "!=", "<", ">", "<=", ">="}:
            return False
        left, right = b.sides(node)
        return (
            "".join(b.raw(left).split()) == element
            and right.type == "char_literal"
            or "".join(b.raw(right).split()) == element
            and left.type == "char_literal"
        )

    if not character_test(r.condition(body[1])):
        return None
    return (
        position + 4,
        name,
        [
            M.Simple(M.PROCESS, f"{count} = длина {name}"),
            M.Simple(M.PROCESS, f"Привести {name} к нижнему регистру"),
        ],
    )

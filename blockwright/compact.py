"""Одна учебная схема для точки входа и простых функций её файла."""

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from . import model as M
from .output_study import _index_disposable, _loop_header
from .parse import _params
from .study import StudyBuilder

_IDENT = r"[A-Za-z_]\w*"
_ATOM = re.compile(
    rf""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|(?:\.|->|::)\s*{_IDENT}|{_IDENT}"""
)
_PARAMETER = re.compile(
    rf"(?:const )?(?P<type>int|long long|(?:std::)?vector<int>(?:::(?:const_)?iterator)?)"
    rf"\s*(?:&\s*)?(?P<name>{_IDENT})(?:\s*\[(?:{_IDENT}|\d+)?\]){{0,2}}"
)
_ASSIGNMENT = re.compile(rf"({_IDENT})\s*=\s*(?!=)(.+)")


def _nodes(node: Any) -> Iterator[Any]:
    stack = [node]
    while stack:
        child = stack.pop()
        yield child
        stack.extend(reversed(child.named_children))


def _replace_names(text: str, names: dict[str, str]) -> str:
    return _ATOM.sub(lambda match: names.get(match[0], match[0]), text)


def _copy_for_call(item: Any, names: dict[str, str]) -> Any:
    if isinstance(item, M.Simple):
        return replace(item, text=_replace_names(item.text, names))
    if isinstance(item, M.Seq):
        return M.Seq([_copy_for_call(child, names) for child in item.items])
    if isinstance(item, M.If):
        return M.If(
            _replace_names(item.cond, names),
            _copy_for_call(item.then_, names),
            _copy_for_call(item.else_, names),
        )
    if isinstance(item, M.ForLoop):
        return replace(
            item,
            body=_copy_for_call(item.body, names),
            header=_replace_names(item.header, names),
            cond=None if item.cond is None else _replace_names(item.cond, names),
            init=_copy_for_call(item.init, names),
            update=_copy_for_call(item.update, names),
        )
    return item


def _inlineable(item: Any) -> bool:
    if isinstance(item, M.Simple):
        return not item.terminal
    if isinstance(item, M.Seq):
        return all(_inlineable(child) for child in item.items)
    if isinstance(item, M.If):
        return _inlineable(item.then_) and _inlineable(item.else_)
    if isinstance(item, M.ForLoop):
        return _inlineable(item.body)
    return item is None


def _guarded_body(body: M.Seq, guard: str | None) -> M.Seq:
    """Убирает повторный ранний выход только под совпадающей внешней проверкой."""
    if (
        body.items
        and isinstance(first := body.items[0], M.If)
        and first.else_ is None
        and guard == first.cond
        and isinstance(first.then_, M.Seq)
        and first.then_.items == [M.Return("")]
    ):
        return M.Seq(body.items[1:])
    return body


def _without_overwritten_zeroes(body: M.Seq, integer_names: set[str]) -> M.Seq:
    """Скрывает начальные нули локальных чисел, если первое использование — запись."""
    items = list(body.items)
    pending: dict[str, tuple[int, int]] = {}
    omitted: dict[int, set[int]] = {}
    prelude = True
    for index, item in enumerate(items):
        if not isinstance(item, M.Simple):
            prelude = False
            for name in set(re.findall(_IDENT, repr(item))) & pending.keys():
                pending.pop(name)
            continue
        text = item.text.removeprefix("Ввод ")
        if item.kind == M.INPUT and all(
            re.fullmatch(_IDENT, part.strip()) for part in text.split(",")
        ):
            for name in set(_ATOM.findall(text)) & pending.keys():
                owner, offset = pending.pop(name)
                omitted.setdefault(owner, set()).add(offset)
            prelude = False
            continue
        for offset, line in enumerate(text.splitlines()):
            assign = _ASSIGNMENT.fullmatch(line) if item.kind == M.PROCESS else None
            names = set(_ATOM.findall(line))
            if assign is not None and assign[1] not in _ATOM.findall(assign[2]):
                name = assign[1]
                names.discard(name)
                if name in pending:
                    owner, old_offset = pending.pop(name)
                    omitted.setdefault(owner, set()).add(old_offset)
                if prelude and name in integer_names and assign[2] == "0":
                    pending[name] = (index, offset)
            for name in names & pending.keys():
                pending.pop(name)
        if item.kind != M.PROCESS:
            prelude = False
    for index, offsets in omitted.items():
        item = items[index]
        text = "\n".join(
            line
            for offset, line in enumerate(item.text.splitlines())
            if offset not in offsets
        )
        items[index] = replace(item, text=text) if text else None
    return M.Seq([item for item in items if item is not None])


class CompactProgram:
    def __init__(self, source: Any, opts: Any, known: set[str]) -> None:
        from .project import outline

        self.source = source
        self.opts = opts
        self.known = known
        infos = outline(source)
        counts = Counter(info["base"] for info in infos)
        prototypes = {
            source.src[name.start_byte : name.end_byte].decode()
            for node in _nodes(source.tree.root_node)
            if node.type == "function_declarator"
            and node.parent.type == "declaration"
            and (name := node.child_by_field_name("declarator")) is not None
        }
        self.functions = {
            info["name"]: info
            for info in infos
            if info["name"] == info["base"]
            and not info["main"]
            and info["body"].parent.type == "function_definition"
            and info["body"].parent.parent.type == "translation_unit"
            and counts[info["base"]] == 1
            and info["name"] not in prototypes
        }
        self.readers: dict[str, int | None] = {}
        self.templates: dict[str, M.Seq] = {}

    def build(self, info: dict) -> M.Seq:
        if not info["main"]:
            return StudyBuilder(
                self.source.src, self.opts, self.known, self.source.spec
            ).build_body(info["body"])
        builder = self.builder(frozenset())
        body = builder.build_body(info["body"], is_main=True)
        return _without_overwritten_zeroes(body, builder.local_integers)

    def builder(self, active: frozenset[str]) -> "CompactBuilder":
        return CompactBuilder(self, active)

    def reader(self, name: str, builder: "CompactBuilder") -> int | None:
        from .compact_input import read_int_parameter_count

        if name not in self.readers:
            self.readers[name] = None
            info = self.functions[name]
            count = (
                None
                if _uses_macro(builder, info["body"])
                else read_int_parameter_count(builder, info)
            )
            statements = builder._statements(info["body"])
            if (
                count is None
                and len(statements) == 1
                and not _params(builder.src, info["body"].parent, builder.spec)
                and builder.raw(info["body"].parent.child_by_field_name("type"))
                == "int"
            ):
                result = statements[0]
                if result.type == "return_statement":
                    children = builder.named(result)
                    if len(children) == 1 and builder._read_call(children[0]):
                        count = 0
            self.readers[name] = count
        return self.readers[name]

    def template(self, name: str, active: frozenset[str]) -> M.Seq:
        if name not in self.templates:
            info = self.functions[name]
            builder = self.builder(active | {name})
            body = builder.build_body(info["body"])
            self.templates[name] = builder.special_helper(info) or body
        return self.templates[name]


class CompactBuilder(StudyBuilder):
    def __init__(self, program: CompactProgram, active: frozenset[str]) -> None:
        super().__init__(
            program.source.src, program.opts, program.known, program.source.spec
        )
        self.program = program
        self.active = active

    def build_body(self, body: Any, is_main: bool = False) -> M.Seq:
        self.argument_types = _argument_types(self, body)
        chart = super().build_body(body, is_main)
        self.local_integers = {
            name
            for name, types in self.argument_types.items()
            if name in self._integer_names
            and types in ({("int", 0)}, {("long long", 0)})
        }
        return chart

    def _local_call(self, node: Any) -> str | None:
        if node is None or node.type != "call_expression":
            return None
        name = self.raw(node.child_by_field_name("function"))
        if (
            name in self.program.functions
            and name not in self.active
            and name not in self._shadowed
        ):
            return name
        return None

    def _read_call(self, node: Any) -> bool:
        name = self._local_call(node)
        if name is None:
            return False
        args = self.call_args(node)
        count = self.program.reader(name, self)
        if count is None or len(args) != count:
            return False
        return all(_pure_bound(self, self.raw(arg)) for arg in args[-2:]) and (
            count != 3 or self._read_prompt(args[0])
        )

    def _read_prompt(self, arg: Any) -> bool:
        if arg.type == "string_literal":
            return True
        if arg.type != "identifier":
            return False
        # Вызов принимает уже вычисленную строку, включая формирование подписи ячейки.
        return self.raw(arg) in self._string_names

    def _assigned_read(self, expression: Any) -> M.Simple | None:
        if expression is None or expression.type != "assignment_expression":
            return None
        target, value = self.sides(expression)
        if (
            self.op_of(expression) == "="
            and re.fullmatch(rf"{_IDENT}(?:\[{_IDENT}\]){{0,2}}", self.raw(target))
            and self._read_call(value)
        ):
            return M.Simple(M.INPUT, "Ввод " + self.t(target))
        return None

    def _omit_output(self, node: Any) -> bool:
        if node.type != "expression_statement":
            return False
        output = self._stream_parts(self._expr(node))
        if not output or output[0] != M.OUTPUT:
            return False
        parts = output[1]
        if all(
            self._string_value(part) is not None or self._display_manipulator(part)
            for part in parts
        ):
            message = (self._static_stream_output(node) or "").strip()
            return bool(
                re.fullmatch(
                    r"={3,}|РЕЗУЛЬТАТ|ОБРАБОТКА (?:МАССИВА|МАТРИЦЫ)|СУММЫ ДИАГОНАЛЕЙ МАТРИЦЫ",
                    message,
                )
                or message.startswith(
                    (
                        "Введите ",
                        "Выберите способ заполнения",
                        "1 - Ручной ввод",
                        "2 - Случайные числа",
                        "Ручное заполнение матрицы",
                        "Исходная матрица:",
                        "Исходный массив:",
                        "Матрица после обмена строк:",
                        "Результаты поиска:",
                        "Чётные числа (по возрастанию):",
                        "Нечётные числа (по убыванию):",
                        "Матрица заполнена случайными числами.",
                        "В массиве нет отрицательных элементов.",
                        "Обмен не требуется: минимальная и ",
                        "Программа успешно завершена.",
                    )
                )
            )
        literal = "".join(self._string_value(part) or "" for part in parts).strip()
        variables = [
            self.raw(part)
            for part in parts
            if self._string_value(part) is None and not self._display_manipulator(part)
        ]
        if literal.startswith(("Допустимый диапазон:", "Введите элементы матрицы")):
            return all(re.fullmatch(r"[A-Z][A-Z_0-9]*", value) for value in variables)
        return (
            literal.startswith("Строки ")
            and literal.endswith("успешно поменяны местами.")
            and all(re.fullmatch(rf"{_IDENT}\s*\+\s*1", value) for value in variables)
        )

    def k_simple(self, node: Any, rule: dict) -> list[object]:
        if node.type == "declaration":
            result = self._assignment_call(node)
            if result is not None:
                return result
        return super().k_simple(node, rule)

    def _assignment_call(self, node: Any) -> list[object] | None:
        declarations = node.children_by_field_name("declarator")
        if len(declarations) != 1 or declarations[0].type != "init_declarator":
            return None
        decl = declarations[0]
        target = decl.child_by_field_name("declarator")
        value = decl.child_by_field_name("value")
        if target is None or target.type != "identifier":
            return None
        if self._read_call(value):
            return [M.Simple(M.INPUT, "Ввод " + self.t(target))]
        name = self._local_call(value)
        if name is not None:
            result = self._inline(name, value, target=self.t(target))
            if result is not None:
                return result
        return None

    def k_expression(self, node: Any, rule: dict) -> list[object]:
        if self._omit_output(node):
            return []
        expression = self._expr(node)
        if read := self._assigned_read(expression):
            return [read]
        if name := self._local_call(expression):
            result = self._inline(name, expression, call_statement=node)
            if result is not None:
                return result
        return super().k_expression(node, rule)

    def k_for(self, node: Any, rule: dict) -> list[object]:
        fill = self._input_fill(node)
        return [fill] if fill is not None else super().k_for(node, rule)

    def _input_fill(self, outer: Any) -> M.Simple | None:
        indices = []
        sizes = []
        node = outer
        for _ in range(2):
            header = _loop_header(self, node)
            if header is None:
                return None
            index, size, local = header
            if index in indices or (
                not local and not _index_disposable(self, outer, index)
            ):
                return None
            indices.append(index)
            sizes.append(size)
            body = self._statements(node.child_by_field_name("body"))
            if len(body) == 1 and body[0].type == "for_statement":
                node = body[0]
                continue
            if not body or len(body) > 2:
                return None
            assignment = self._expr(body[-1])
            read = self._assigned_read(assignment)
            if read is None or (
                len(body) == 2 and not _indexed_prompt(self, body[0], assignment)
            ):
                return None
            caption = read.text.removeprefix("Ввод ")
            array, _, index_text = caption.partition("[")
            if index_text != "][".join(indices) + "]":
                return None
            if self._array_ranks.get(array) != len(indices) or any(
                name in indices for name in sizes
            ):
                return None
            return M.Simple(
                M.INPUT, "Ввод " + array + "".join(f"[{size}]" for size in sizes)
            )
        return None

    def k_if(self, node: Any, rule: dict) -> list[object]:
        result = super().k_if(node, rule)
        if len(result) != 1 or not isinstance(branch := result[0], M.If):
            return result
        if isinstance(branch.else_, M.Seq) and not branch.else_.items:
            branch.else_ = None
        if isinstance(branch.then_, M.Seq) and not branch.then_.items:
            if branch.else_ is None:
                if self._simple_condition(branch.cond):
                    return []
            elif (
                match := re.fullmatch(rf"({_IDENT})\s*==\s*({_IDENT})", branch.cond)
            ) and self._simple_condition(branch.cond):
                branch.cond = f"{match[1]} != {match[2]}"
                branch.then_, branch.else_ = branch.else_, None
        return result

    def _simple_condition(self, condition: str) -> bool:
        match = re.fullmatch(
            rf"({_IDENT})\s*(?:==|!=|<=|>=|<|>)\s*({_IDENT}|\d+)", condition
        )
        return (
            match is not None
            and match[1] in self._integer_names
            and (match[2].isdecimal() or match[2] in self._integer_names)
        )

    def k_try(self, node: Any, rule: dict) -> list[object]:
        if _reserve_guard(self, node):
            return []
        return super().k_try(node, rule)

    def _inline(
        self, name: str, call: Any, *, target: str = "", call_statement: Any = None
    ) -> list[object] | None:
        args = self.call_args(call)
        info = self.program.functions[name]
        definition = info["body"].parent
        params = _params(self.src, definition, self.spec)
        if len(params) != len(args):
            return None
        signature = definition.child_by_field_name("declarator")
        param_list = signature.child_by_field_name("parameters")
        if param_list is None:
            return None
        parameters = [self.t(param) for param in self.named(param_list)]
        if len(params) != len(parameters) or any(
            not _PARAMETER.fullmatch(param)
            or ("vector<int>" in param and "iterator" not in param and "&" not in param)
            for param in parameters
        ):
            return None
        if call_statement is not None and not _uses_macro(self, info["body"]):
            iterator_output = _iterator_output(self, info, args)
            if iterator_output:
                complete = args[0].type == "identifier" and [
                    self.t(arg) for arg in args[1:]
                ] == [f"{self.raw(args[0])}.cbegin()", f"{self.raw(args[0])}.cend()"]
                if complete and self._initial_output(call_statement):
                    return []
                return [iterator_output]
        if not all(arg.type == "identifier" for arg in args):
            return None
        names = dict(zip(params, map(self.raw, args)))
        if any(value in self._macro_names for value in names.values()):
            return None
        helper = self.program.template(name, self.active) if not target else None
        if not _safe_bindings(self, info, names, parameters):
            return None
        if self.raw(definition.child_by_field_name("type")) != "void" and not target:
            return None
        if target:
            result = _parity_partition(self, info["body"], params, names, target)
            return [result] if result else None
        body = _copy_for_call(helper, names)
        guard = self._else_condition(call_statement)
        body = _guarded_body(body, guard)
        if not _inlineable(body):
            return None
        if (
            call_statement is not None
            and self._initial_output(call_statement)
            and _full_array_output(self, info["body"], body, args)
        ):
            return []
        return body.items

    def _else_condition(self, statement: Any) -> str | None:
        if statement is None or statement.parent is None:
            return None
        parent = statement.parent
        if (
            parent.type == "compound_statement"
            and self._statements(parent)[0] != statement
        ):
            return None
        alternate = parent.parent if parent.type == "compound_statement" else parent
        if alternate is None or alternate.type != "else_clause":
            return None
        outer = alternate.parent
        condition = self.cond_text(outer.child_by_field_name("condition"))
        return condition if self._simple_condition(condition) else None

    def _initial_output(self, statement: Any) -> bool:
        previous = statement.prev_named_sibling
        while previous is not None and previous.type == "comment":
            previous = previous.prev_named_sibling
        return (
            (self._static_stream_output(previous) or "").rstrip(":").lower()
            in {"исходная матрица", "исходный массив"}
            if previous is not None
            else False
        )

    def special_helper(self, info: dict) -> M.Seq | None:
        from .compact_input import vector_input

        if _uses_macro(self, info["body"]):
            return None
        single = vector_input(self, info) or _random_matrix(self, info)
        return M.Seq([single]) if single is not None else _sort_parts(self, info)


def _syntax(builder: StudyBuilder, node: Any) -> str:
    return "".join(
        builder.raw(child)
        for child in _nodes_with_tokens(node)
        if child.type != "comment"
    )


def _nodes_with_tokens(node: Any) -> Iterator[Any]:
    stack = [node]
    while stack:
        child = stack.pop()
        if child.type == "comment":
            continue
        if child.child_count and child.type not in {
            "string_literal",
            "raw_string_literal",
            "char_literal",
        }:
            stack.extend(reversed(child.children))
        else:
            yield child


def _pure_bound(builder: CompactBuilder, text: str) -> bool:
    value = re.sub(r"\s+", "", text).removeprefix("-")
    return (
        value.isdecimal()
        or (value.isupper() and value in builder._integer_names)
        or (
            re.fullmatch(r"std::numeric_limits<int>::(?:min|max)\(\)", value)
            is not None
            and not {"std", "numeric_limits", "min", "max"} & builder._macro_names
        )
    )


def _indexed_prompt(builder: CompactBuilder, decl: Any, assignment: Any) -> bool:
    items = decl.children_by_field_name("declarator")
    if (
        len(items) != 1
        or builder.raw(decl.child_by_field_name("type")) != "std::string"
    ):
        return False
    name = builder.raw(items[0].child_by_field_name("declarator"))
    target, call = builder.sides(assignment)
    args = builder.call_args(call)
    if not name or len(args) != 3 or builder.raw(args[0]) != name:
        return False
    indices = re.findall(rf"\[({_IDENT})\]", builder.raw(target))
    parts = ['"Элемент ["']
    for position, index in enumerate(indices):
        if position:
            parts.append('"]["')
        parts.append(f"std::to_string({index}+1)")
    parts.append('"]: "')
    value = items[0].child_by_field_name("value")
    return value is not None and _syntax(builder, value) == "+".join(parts)


def _safe_bindings(
    builder: CompactBuilder, info: dict, names: dict[str, str], parameters: list[str]
) -> bool:
    values = set(names.values())
    if len(values) != len(names):
        return False
    for value, parameter in zip(names.values(), parameters, strict=True):
        match = _PARAMETER.fullmatch(parameter)
        key = (match["type"].removeprefix("std::"), parameter.count("["))
        if builder.argument_types.get(value) != {key}:
            return False
    body = info["body"]
    copied = {
        name
        for name, parameter in zip(names, parameters, strict=True)
        if "&" not in parameter and "[" not in parameter
    }
    # В этих двух протоколах появление аргумента вызова проверено целиком.
    allow_copied_arguments = bool(copied and builder.special_helper(info))
    collisions = values - names.keys()
    for node in _nodes(body):
        if node.type == "declaration":
            for child in node.children_by_field_name("declarator"):
                while child is not None and child.type != "identifier":
                    child = child.child_by_field_name("declarator")
                if builder.raw(child) in names or builder.raw(child) in values:
                    return False
        if node.type in {"assignment_expression", "update_expression"}:
            target = node.child_by_field_name("left") or node.child_by_field_name(
                "argument"
            )
            if builder.raw(target) in copied:
                return False
        if (
            not allow_copied_arguments
            and copied
            and (
                node.type in {"argument_list", "pointer_expression"}
                or (
                    node.type == "init_declarator"
                    and node.child_by_field_name("declarator").type
                    == "reference_declarator"
                )
            )
            and any(
                child.type == "identifier" and builder.raw(child) in copied
                for child in _nodes(node)
            )
        ):
            return False
        if node.type == "identifier" and builder.raw(node) in collisions:
            return False
    return not _uses_macro(builder, body)


def _full_array_output(
    builder: CompactBuilder, definition_body: Any, rendered_body: M.Seq, args: list[Any]
) -> bool:
    statements = builder._statements(definition_body)
    if len(statements) != 1 or statements[0].type != "for_statement":
        return False
    if len(rendered_body.items) != 1:
        return False
    output = rendered_body.items[0]
    if not isinstance(output, M.Simple) or output.kind != M.OUTPUT:
        return False
    for argument in args:
        name = builder.raw(argument)
        if (rank := builder._array_ranks.get(name)) and re.fullmatch(
            rf"{re.escape(name)}(?:\[{_IDENT}\]){{{rank}}}", output.text
        ):
            return True
    return False


def _uses_macro(builder: StudyBuilder, body: Any) -> bool:
    return bool(builder._macro_names) and any(
        node.type
        in {
            "identifier",
            "namespace_identifier",
            "field_identifier",
            "type_identifier",
            "primitive_type",
        }
        and builder.raw(node) in builder._macro_names
        for node in _nodes(body)
    )


def _argument_types(
    builder: CompactBuilder, body: Any
) -> dict[str, set[tuple[str, int]]]:
    result: dict[str, set[tuple[str, int]]] = {}
    declaration = body.parent.child_by_field_name("declarator")
    for root in (declaration, body):
        if root is None:
            continue
        for node in _nodes(root):
            if node.type not in {"declaration", "parameter_declaration"}:
                continue
            typ = builder.t(node.child_by_field_name("type")).removeprefix("std::")
            if any(builder.raw(child) == "volatile" for child in node.named_children):
                typ = ""
            for binding in node.children_by_field_name("declarator"):
                declared_type = typ
                if typ == "auto" and binding.type == "init_declarator":
                    expr = binding.child_by_field_name("value")
                    if expr is not None and expr.type == "call_expression":
                        name = builder.raw(expr.child_by_field_name("function"))
                        info = builder.program.functions.get(name)
                        if info:
                            declared_type = builder.t(
                                info["body"].parent.child_by_field_name("type")
                            ).removeprefix("std::")
                dimensions = 0
                while binding is not None and binding.type != "identifier":
                    dimensions += binding.type == "array_declarator"
                    if binding.type == "reference_declarator":
                        binding = next(iter(binding.named_children), None)
                    elif binding.type in {"init_declarator", "array_declarator"}:
                        binding = binding.child_by_field_name("declarator")
                    else:
                        binding = None
                if binding is not None:
                    result.setdefault(builder.raw(binding), set()).add(
                        (declared_type, dimensions)
                    )
    return result


def _iterator_output(
    builder: CompactBuilder, info: dict, args: list[Any]
) -> M.Simple | None:
    params = _params(builder.src, info["body"].parent, builder.spec)
    if len(params) != 3 or args[0].type != "identifier":
        return None
    if builder.argument_types.get(builder.raw(args[0])) != {("vector<int>", 0)}:
        return None
    _, first, last = params
    body = _syntax(builder, info["body"])
    expected = (
        f'{{if({first}=={last}){{std::cout<<"нет элементов";}}'
        f"else{{for(autocurrent={first};current!={last};++current)"
        r"{std::cout<<*current<<' ';}}std::cout<<'\n';}"
    )
    if body != expected:
        return None
    array, start, end = [builder.t(arg) for arg in args]
    allowed = rf"{re.escape(array)}\.c(?:begin|end)\(\)|{_IDENT}"
    if not (re.fullmatch(allowed, start) and re.fullmatch(allowed, end)):
        return None
    start = "0" if start == f"{array}.cbegin()" else start
    end = "конец" if end == f"{array}.cend()" else end
    return M.Simple(M.OUTPUT, f"Вывод {array}[{start} … {end})")


def _parity_partition(
    builder: CompactBuilder,
    body: Any,
    params: list[str],
    names: dict[str, str],
    target: str,
) -> M.Simple | None:
    if len(params) != 1:
        return None
    param = params[0]
    prefix = f"{{returnstd::stable_partition({param}.begin(),{param}.end(),"
    pattern = re.escape(prefix) + rf"\[\]\(int({_IDENT})\)\{{return\1%2==0;\}}\);\}}"
    if re.fullmatch(pattern, _syntax(builder, body)):
        return M.Simple(
            M.PROCESS,
            f"{target} = граница чётных и нечётных после разделения {names[param]}",
        )
    return None


def _reserve_guard(builder: CompactBuilder, node: Any) -> bool:
    pattern = (
        rf"try\{{({_IDENT})\.reserve\(static_cast<std::size_t>\(({_IDENT})\)\);\}}"
        rf'catch\(conststd::exception&({_IDENT})\)\{{std::cerr<<"[^"\n]*"<<\3\.what\(\)'
        r"<<'\\n';returnEXIT_FAILURE;\}"
    )
    match = re.fullmatch(pattern, _syntax(builder, node))
    if not match or match[1] in builder._macro_names:
        return False
    previous = node
    while previous.prev_named_sibling is not None:
        previous = previous.prev_named_sibling
        if _syntax(builder, previous) == f"std::vector<int>{match[1]};":
            return True
    return False


def _random_matrix(builder: CompactBuilder, info: dict) -> M.Simple | None:
    params = _params(builder.src, info["body"].parent, builder.spec)
    if len(params) != 3:
        return None
    matrix, rows, columns = map(re.escape, params)
    pattern = (
        r"\{std::mt19937generator;try\{std::random_devicerandomDevice;"
        r"generator\.seed\(randomDevice\(\)\);\}catch\(\.\.\.\)\{"
        r"constautoseed=std::chrono::high_resolution_clock::now\(\)"
        r"\.time_since_epoch\(\)\.count\(\);"
        r"generator\.seed\(static_cast<std::mt19937::result_type>\(seed\)\);\}"
        rf"std::uniform_int_distribution<int>distribution\((-?{_IDENT}),({_IDENT})\);"
        rf"for\(introw=0;row<{rows};row\+\+\)\{{"
        rf"for\(intcolumn=0;column<{columns};column\+\+\)\{{"
        rf"{matrix}\[row\]\[column\]=distribution\(generator\);\}}\}}\}}"
    )
    match = re.fullmatch(pattern, _syntax(builder, info["body"]))
    if match:
        array, n, m = params
        return M.Simple(
            M.PROCESS, f"{array}[{n}][{m}] = random({match[1]}, {match[2]})"
        )
    return None


def _sort_parts(builder: CompactBuilder, info: dict) -> M.Seq | None:
    params = _params(builder.src, info["body"].parent, builder.spec)
    if len(params) != 2:
        return None
    array, middle = params
    prefix = f"{{std::sort({array}.begin(),{middle});std::sort({middle},{array}.end(),"
    pattern = (
        re.escape(prefix)
        + rf"\[\]\(int({_IDENT}),int({_IDENT})\)\{{return\1>\2;\}}\);\}}"
    )
    if not re.fullmatch(pattern, _syntax(builder, info["body"])):
        return None
    return M.Seq(
        [
            M.Simple(M.PROCESS, f"Сортировать {array}[0 … {middle}) по возрастанию"),
            M.Simple(M.PROCESS, f"Сортировать {array}[{middle} … конец) по убыванию"),
        ]
    )

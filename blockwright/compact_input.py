"""Узкое распознавание известных протоколов проверяемого ввода C++."""

import re
from typing import Any

from . import model as M

_TOKEN = re.compile(r"@\w+|'(?:\\.|[^'\\])*'|\w+|::|>>|<<|==|!=|>=|<=|&&|\|\||\S")


def _template(text: str) -> tuple[str, ...]:
    return tuple(_TOKEN.findall(text))


_SCALAR_TWO = _template(r"""
{
    std::string token;
    int value = 0;
    while (std::cin >> token) {
        const char* first = token.data();
        const char* last = first + token.size();
        const auto res = std::from_chars(first, last, value);
        if (res.ec == std::errc() && res.ptr == last && value >= @P0 && value <= @P1)
            return value;
        std::cout << @STRING << @P0 << @STRING << @P1 << @STRING;
    }
    std::cout << std::endl << @STRING << std::endl;
    std::exit(EXIT_FAILURE);
}
""")

_SCALAR_THREE = _template(r"""
{
    std::string input;
    int number = 0;
    while (true) {
        std::cout << @P0;
        if (!(std::cin >> input)) {
            std::cerr << @STRING;
            std::exit(EXIT_FAILURE);
        }
        const char* first = input.data();
        const char* last = first + input.size();
        const auto result = std::from_chars(first, last, number);
        if (result.ec == std::errc() && result.ptr == last && number >= @P1 && number <= @P2) {
            return number;
        }
        std::cout << @STRING << @P1 << @STRING << @P2 << @STRING;
    }
}
""")

_VECTOR = _template(r"""
{
    std::string line;
    std::cout << @STRING << @P1 << @STRING;
    std::cin.ignore(std::numeric_limits<std::streamsize>::max(), '\n');
    if (!std::getline(std::cin, line)) {
        std::cerr << @STRING;
        std::exit(EXIT_FAILURE);
    }
    std::stringstream inputStream(line);
    std::string token;
    int number = 0;
    while (inputStream >> token) {
        if (@P0.size() >= static_cast<std::size_t>(@P1)) {
            std::cout << @STRING;
            std::exit(EXIT_FAILURE);
        }
        const char* first = token.data();
        const char* last = first + token.size();
        const auto result = std::from_chars(first, last, number);
        if (result.ec != std::errc() || result.ptr != last) {
            std::cout << @STRING << token << @STRING;
            std::exit(EXIT_FAILURE);
        }
        @P0.push_back(number);
    }
    if (@P0.size() < static_cast<std::size_t>(@P1)) {
        std::cout << @STRING << @P0.size() << @STRING << @P1 << @STRING;
        std::exit(EXIT_FAILURE);
    }
}
""")

_IDENTIFIER = r"[A-Za-z_][A-Za-z_0-9]*"
_SCALAR_SIGNATURES = (
    re.compile(
        rf"int\s+{_IDENTIFIER}\s*\(\s*int\s+({_IDENTIFIER})\s*,\s*int\s+({_IDENTIFIER})\s*\)"
    ),
    re.compile(
        rf"int\s+{_IDENTIFIER}\s*\(\s*const\s+std\s*::\s*string\s*&\s*({_IDENTIFIER})\s*,\s*int\s+({_IDENTIFIER})\s*,\s*int\s+({_IDENTIFIER})\s*\)"
    ),
)
_VECTOR_SIGNATURE = re.compile(
    rf"void\s+{_IDENTIFIER}\s*\(\s*std\s*::\s*vector\s*<\s*int\s*>\s*&\s*({_IDENTIFIER})\s*,\s*int\s+({_IDENTIFIER})\s*\)"
)


def _body_and_signature(builder: Any, info: dict[str, Any]) -> tuple[Any, str] | None:
    body = info.get("body")
    node = info.get("node") or (body.parent if body is not None else None)
    if (
        body is None
        or node is None
        or node.type != "function_definition"
        or body.has_error
    ):
        return None
    signature = builder.src[node.start_byte : body.start_byte].decode("utf-8")
    return body, signature


def _tokens(builder: Any, body: Any, params: tuple[str, ...]) -> tuple[str, ...]:
    replacements = {name: f"@P{i}" for i, name in enumerate(params)}
    result: list[str] = []
    stack = [body]
    while stack:
        node = stack.pop()
        if node.type == "comment":
            continue
        if node.type in {"string_literal", "raw_string_literal"}:
            result.append("@STRING")
        elif node.type == "char_literal" or not node.child_count:
            value = builder.raw(node)
            result.append(
                replacements.get(value, value) if node.type == "identifier" else value
            )
        else:
            stack.extend(reversed(node.children))
    return tuple(result)


def read_int_parameter_count(builder: Any, info: dict[str, Any]) -> int | None:
    """Возвращает число параметров только для доказанного протокола ввода."""
    found = _body_and_signature(builder, info)
    if found is None:
        return None
    body, signature = found
    for pattern, template in zip(_SCALAR_SIGNATURES, (_SCALAR_TWO, _SCALAR_THREE)):
        match = pattern.fullmatch(signature.strip())
        if (
            match
            and len(set(match.groups())) == len(match.groups())
            and _tokens(builder, body, match.groups()) == template
        ):
            return len(match.groups())
    return None


def vector_input(builder: Any, info: dict[str, Any]) -> M.Simple | None:
    """Сворачивает только полный известный протокол чтения вектора."""
    found = _body_and_signature(builder, info)
    if found is None:
        return None
    body, signature = found
    match = _VECTOR_SIGNATURE.fullmatch(signature.strip())
    if not match or len(set(match.groups())) != 2:
        return None
    if _tokens(builder, body, match.groups()) != _VECTOR:
        return None
    array, count = match.groups()
    return M.Simple(M.INPUT, f"Ввод {array}[{count}]")

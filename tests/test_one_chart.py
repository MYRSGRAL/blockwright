"""Регрессии учебного профиля с одной схемой на файл."""

from pathlib import Path
from xml.etree import ElementTree

import pytest

from blockwright import vendored

vendored.activate()

from blockwright import model as M
from blockwright import project
from blockwright.cli import Opts, main
from tests.test_input_study import walk

ЧТЕНИЕ = r"""
int readInt(int lo, int hi) {
    std::string token;
    int value = 0;
    while (std::cin >> token) {
        const char* first = token.data();
        const char* last = first + token.size();
        const auto res = std::from_chars(first, last, value);
        if (res.ec == std::errc() && res.ptr == last && value >= lo && value <= hi)
            return value;
        std::cout << "Нужно число от " << lo << " до " << hi << ".";
    }
    std::cout << std::endl << "Ввод прерван" << std::endl;
    std::exit(EXIT_FAILURE);
}
"""
ПРОГРАММА = """
void sumDiagonal(const int a[10][10], int size, int& out) {
    out = 0;
    for (int i = 0; i < size; i++) {
        out += a[i][i];
    }
}
int main() {
    int a[10][10], n, sum;
    std::cout << "Введите порядок:";
    n = readInt(1, 10);
    for (int p = 0; p < n; p++)
        for (int q = 0; q < n; q++)
            a[p][q] = readInt(-9, 9);
    sumDiagonal(a, n, sum);
    std::cout << sum << '\\n';
    std::cout << "Программа успешно завершена.";
}
"""


def схема(tmp_path: Path, код: str) -> list[object]:
    файл = tmp_path / "пример.cpp"
    файл.write_text(код, encoding="utf-8")
    исходник = project.load(str(файл))
    assert исходник is not None
    схемы = project.charts(исходник, Opts(one_chart=True), исходник.known)
    assert [схема.info["name"] for схема in схемы] == ["main"]
    return list(walk(схемы[0].body))


def test_раскрывает_вычисление_и_сворачивает_ввод(tmp_path: Path) -> None:
    элементы = схема(tmp_path, ЧТЕНИЕ + ПРОГРАММА)
    блоки = [элемент for элемент in элементы if isinstance(элемент, M.Simple)]
    assert [блок.text for блок in блоки if блок.kind == M.INPUT] == ["n", "a[n][n]"]
    assert [блок.text for блок in блоки if блок.kind == M.OUTPUT] == ["sum"]
    assert "sum += a[i][i]" in {блок.text for блок in блоки}
    assert not any(блок.kind == M.PREDEF for блок in блоки)


def test_дополнительное_действие_в_readint_не_исчезает(tmp_path: Path) -> None:
    код = ЧТЕНИЕ.replace("return value;", "{ audit(); return value; }") + ПРОГРАММА
    элементы = схема(tmp_path, код)
    блоки = [элемент for элемент in элементы if isinstance(элемент, M.Simple)]
    assert any("n = readInt" in блок.text for блок in блоки)
    assert not any(блок.kind == M.INPUT for блок in блоки)


@pytest.mark.parametrize(
    ("код", "вызов"),
    [
        (
            (
                "void add(int& p){p++;} void f(int x){add(x);}"
                "int main(){int y=1; f(y); std::cout<<y;}"
            ),
            "f(y)",
        ),
        (
            (
                "void f(std::vector<int> v){v[0]=42;}"
                "int main(){std::vector<int> v{1}; f(v); std::cout<<v[0];}"
            ),
            "f(v)",
        ),
        (
            (
                "void f(int x){if(x==0){return;} std::cout<<x;}"
                "int main(){int y=1;if(y==0){}else{y=0;f(y);}}"
            ),
            "f(y)",
        ),
    ],
)
def test_сохраняет_вызов_при_недоказанной_подстановке(
    tmp_path: Path, код: str, вызов: str
) -> None:
    блоки = схема(tmp_path, код)
    assert any(
        блок.kind == M.PREDEF and блок.text == вызов
        for блок in блоки
        if isinstance(блок, M.Simple)
    )


def test_заголовок_не_скрывает_вывод_значения(tmp_path: Path) -> None:
    блоки = схема(
        tmp_path,
        "void show(int x){std::cout << x;}"
        'int main(){int answer=42;std::cout<<"Исходный массив:";show(answer);}',
    )
    assert [
        блок.text
        for блок in блоки
        if isinstance(блок, M.Simple) and блок.kind == M.OUTPUT
    ] == ["answer"]


def test_сохраняет_начальное_значение_при_чтении_в_ветке(tmp_path: Path) -> None:
    блоки = схема(
        tmp_path,
        "int main(){int x=0, choice=0;std::cin>>choice;"
        "if(choice==1){std::cout<<x;}x=1;std::cout<<x;}",
    )
    действия = {
        блок.text
        for блок in блоки
        if isinstance(блок, M.Simple) and блок.kind == M.PROCESS
    }
    assert "x = 0" in действия
    assert not any("choice = 0" in действие for действие in действия)


@pytest.mark.parametrize(
    ("флаги", "число"), [([], 1), (["--checks", "show"], 3), (["--detail", "full"], 3)]
)
def test_cli_создаёт_одну_схему_на_файл_только_в_учебном_режиме(
    tmp_path: Path, флаги: list[str], число: int
) -> None:
    файл = tmp_path / "пример.cpp"
    файл.write_text(ЧТЕНИЕ + ПРОГРАММА, encoding="utf-8")
    выход = tmp_path / "схемы"
    assert (
        main(
            [str(файл), "--no-ui", "--no-html", "--one-chart", *флаги, "-o", str(выход)]
        )
        == 0
    )
    схемы = list(выход.glob("*.svg"))
    assert len(схемы) == число
    assert ElementTree.parse(выход / "пример__main.svg").getroot().tag.endswith("svg")

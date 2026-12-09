# Blockwright

Blockwright строит учебные блок-схемы из исходников C++. Готовую схему можно вставить в отчёт как SVG или PNG, а блоки и подписи можно поправить в браузерном редакторе.

## Быстрый старт

Нужен Python 3.12 или новее. Выполняйте команды из папки Blockwright.

```sh
git clone https://github.com/MYRSGRAL/blockwright.git
cd blockwright
python -m blockwright examples/grades.cpp --one-chart -o outputs/demo
```

Откройте `outputs/demo/index.html`, чтобы посмотреть результат.

В Windows вместо `python` можно использовать `py -3`. В репозитории есть готовые парсеры для CPython 3.12–3.14 на Windows x64 и Linux x86-64. Если Blockwright сообщает, что не нашёл парсеры, или нужен экспорт через Chromium, установите зависимости в виртуальном окружении.

<details>
<summary>Установка зависимостей</summary>

**Linux и macOS**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m blockwright examples/grades.cpp --one-chart -o outputs/demo
```

**Windows**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m blockwright examples/grades.cpp --one-chart -o outputs/demo
```

</details>

## Схема для своего кода

1. Сохраните исходник в файл с расширением `.cpp`.
2. Передайте путь к файлу. В кавычках можно указывать пути с пробелами.

   ```sh
   python -m blockwright "Моя лабораторная.cpp" --one-chart -o outputs/lab
   ```

3. Откройте `outputs/lab/index.html` в браузере или возьмите готовый `*__main.svg` из той же папки. Флаг `--open` автоматически открывает альбом.

Можно передать несколько файлов или целую папку. В папке Blockwright ищет исходники и во вложенных каталогах. Запуск `python -m blockwright` без аргументов открывает выбор файлов в терминале.

```sh
python -m blockwright examples/grades.cpp examples/grades.en.cpp --one-chart -o outputs/group
python -m blockwright examples --one-chart -o outputs/group
```

Если опустить `-o`, результат появится в папке `блок-схемы` рядом с первым исходником или внутри первой указанной папки.

## Какой режим выбрать

| Что нужно | Параметры |
| --- | --- |
| Одна компактная схема на каждый файл C++ с `main` | `--one-chart` |
| Отдельная учебная схема для каждой функции | Режим по умолчанию |
| Схема только для указанной функции | `--only main` или, например, `--only "calculate*"` |
| Учебная схема с ветками проверок ввода | `--checks show` |
| Подробная схема с исходными выражениями | `--detail full` |
| Полный список параметров | `python -m blockwright --help` |

Учебный режим объединяет распознанные циклы чтения и печати в блоки ввода и вывода. Например, матрица может быть подписана как `a[n][m]`. Вычисления и условия алгоритма остаются на схеме. Флаг `--one-chart` дополнительно раскрывает поддерживаемые локальные функции, сворачивает распознанные проверки ввода и убирает служебные сообщения и распознанную печать исходных данных. Остальные вызовы отображаются как подпрограммы.

Параметры `--checks show` и `--detail full` включают отдельные схемы функций, даже если указан `--one-chart`. Для подробной схемы только одной функции используйте `--detail full --only main`.

## Экспорт для отчёта

SVG и альбом `index.html` создаются по умолчанию. Добавьте `--png`, если нужен PNG с масштабом ×2. Число после флага задаёт другой масштаб.

```sh
python -m blockwright examples/grades.cpp --one-chart --png 2 -o outputs/report
```

Для PNG из командной строки нужен `rsvg-convert` или Chromium, Chrome либо Edge. Для экспорта через браузер установите зависимости из `requirements.txt`. Путь к исполняемому файлу браузера можно указать в переменной `BLOCKWRIGHT_BROWSER`.

Схема по умолчанию непрерывная. Для отчёта на A4 задайте область страницы 605 × 926 CSS-пикселей при 96 dpi. Если схема выше этой области, в папке результата дополнительно появятся страницы с суффиксами `__p01`, `__p02` и так далее.

```sh
python -m blockwright examples/grades.cpp --one-chart --page-width 605 --page-height 926 -o outputs/pages
```

## Редактор

Откройте `index.html` напрямую в браузере. В редакторе можно переместить блоки, изменить подписи, отменить правки и экспортировать схему в SVG или PNG. Для переноса редактируемой схемы сохраните проект в JSON и откройте его в редакторе на другом компьютере.

## Если схема получилась слишком подробной

Blockwright распознаёт типовые конструкции по синтаксису C++. Нестандартные циклы ввода, сложные функции и макросы могут остаться на схеме в исходном виде. В таком случае подписи можно упростить в редакторе. Если схема не построилась, проверьте синтаксис C++. При искажённых русских подписях пересохраните исходник в UTF-8.

## Разработка

```sh
python -m pip install pytest ruff
python -m pytest -q
ruff check blockwright tests tools/vendor.py build.py
```

Проект распространяется по лицензии MIT. Оригинальный проект принадлежит CodedSplash. [Лицензия](LICENSE) · [Оригинальный репозиторий](https://github.com/CodedSplash/blockwright) · [Лицензии зависимостей](THIRD-PARTY-NOTICES.md)

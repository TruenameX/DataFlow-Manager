# UI Scaling & Readability — результат

**Реализовано и проверено. Ожидается повторная визуальная проверка владельцем.** Release commit/tag/push не выполнялись; v0.3 не начата. DataOps Console, палитра, навигация, API и backend сохранены. Новые зависимости не добавлялись.

## Размеры до и после
Все значения ниже — CSSpx при browser default16px, standard density. Измерения Chromium: visual-summary.json (72 records). Физический DPR не изменяет CSS размеры.

| Элемент | До | После100% |125%|150%|
|---|---:|---:|---:|---:|
| Основной текст |14|16|20|24|
| Вспомогательный/Status/Output/menu text |10–12|14|17,5|21|
| Таблица/technical table cells |12|15|18,75|22,5|
| Заголовок страницы |24|28|35|42|
| Заголовок секции |18|20|25|30|
| Main icon |12–20|22|27,5|33|
| Nav icon |20|24|30|36|
| Кнопка |36|40|50|60|
| Поле |38|42|52,5|63|
| Строка таблицы, фактическая |44|47|58,5|70|
| Вкладка |36|40|50|60|
| Global Header |50|56|70|84|
| Activity width |52|60|75|90|
| Status height |26|36|45|54|

Row token46px, но collapsed border даёт фактические47px (fractional border rounding при масштабах). Line-height body1.5, paragraph1.6, controls1.4; auxiliary не уменьшается в compact. Плотности: compact button/input/row-token/tab36/38/40/36; standard40/42/46/40; comfortable44/46/54/44. Scale и density независимы.

## Настройки и реализация
Scale90/100/110/125/150, default100, отдельная кнопка125%. Theme/scale/density/restore находятся в «Внешний вид». Immediate apply; persistence в прежнем dfm-ui-v2 с allowlisted safe fields. Legacy record без scale получает100%, остальные значения сохраняются; invalid values нормализуются. Нет credentials в preferences.

Root font relative to browser default, rem geometry и централизованные semantic tokens; transform:scale и device/user-agent rules отсутствуют. Browser zoom не перехватывается. Lucide размеры заданы CSS tokens; portal tooltips escape scrolling clips и масштабируются. Native select сохраняет платформенное поведение, наследуя размеры/типографику.

Explorer/Output хранят logical sizes при100%; pointer delta делится на actual rem factor, keyboard resizing сохраняется. Responsive layout использует effective CSS viewport; на узком пространстве Explorer overlay закрыт по умолчанию, Output ограничен45dvh. Dialog max-height/scroll, wrapping actions, scrollable table/sticky actions сохраняют доступ к операциям. Context menu выводится за пределы Explorer clipping и при недостатке места открывается вверх, закрывается после выбора. Длинные имена имеют ellipsis и full scalable tooltip.

## Фактически выполненные проверки
- **Frontend regression:33 passed**,0 failed. Все прежние28 плюс5 тестов scale/default/legacy persistence/independence/reset/tooltip. frontend-results.json.
- **Production build PASS**: strict tsc и Vite; static внутри wheel совпадает с frontend dist. build.json. Backend/config/lock hashes27 файлов совпадают с baseline. Полная backend acceptance не повторялась.
- **Real UI E2E PASS**: create/read/PATCH/delete и отмена delete, явный TLS Connection Check PG14 через FastAPI/PG18 при125%; no automatic check. full-matrix-live-results.json.
- Scale90/100/110/125/150 applied; reload и fresh browser context restore; comfortable/compact меняют density при неизменном h1; pointer Explorer/Output при125%, keyboard separator и Ctrl+K, scalable keyboard tooltip17,5px проверены.
- **288 principal screenshots**:8 экранов (Dashboard/catalog/detail/create/edit/check/delete dialog/settings) ×2 темы ×3 scales100/125/150 ×6 viewport. Профили:1024×768,1280×800,1440×900,1536×960,1792×1120,1920×1080 CSSpx.12 contact sheets фактически просмотрены, также исходные laptop125%, narrow150%, dialog, Output. Blocking visual defects не выявлены.
- **HiDPI DPR2**:1536×960 CSSpx, screenshot3072×1920 raster; h1 при125% остаётся35CSSpx. Это эмуляция DPR в Chromium, не заявление о проверке физического дисплея MacBook.
- Адресная финальная проверка menu у нижней границы + повтор CRUD/check/preferences/panels **PASS** (live_results.json/targeted-summary.json). Первый адресный запуск обнаружил popup, перекрывший собственный toggle; исправлено открытием вверх и перепроверено. Этот fail не объявлялся PASS. Полная screenshot-матрица не повторялась для закрытого menu branch.

## Визуальные материалы
[Галерея до/после и всех сочетаний](index.html). Before snapshots сохранены отдельно, не перезаписывают прежнюю приёмку. Dashboard/catalog/settings comparison —1440×900, create comparison использует прежний1024×800 и новый1024×768. Галерея явно показывает масштаб «после». Дополнительно Output, menu и DPR2 originals. На снимках нет заполненных password; raw browser reports/logs owner-only в private stand directory, trace/video/failure screenshots выключены.

## Ресурсы и границы
Повторно использовался только зарегистрированный disposable e401 PG18 и PG14 fixture, с attestation fullID/labels/image/volume/network/loopback/SQL identity и fresh TLS overrides. После последней проверки PG18 exited/PG14 stopped, собственные API/workers/browser закрыты, собственные source rows очищены. PG127.0.0.1:5432/dataflow_pgdata/TASK004 не использовались. Backend frozen hashes — backend-baseline.json/integrity.json. Прежняя приёмка tests/v02 сохранена.

На150% и узком viewport длинные страницы закономерно требуют вертикальной прокрутки; таблица — горизонтальной. Доступность Save/Connection Check подтверждена scroll-into-view assertions, диалог помещается в viewport. Оценка субъективного комфорта на реальном MacBook остаётся за владельцем. Без его повторной визуальной проверки release commit/tag/push запрещены.

## Запуск
После прежней настройки БД/Fernet/CA/allowlist:

```bash
uv --cache-dir .uv-cache run python scripts/build_release.py
uv --cache-dir .uv-cache run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

Открыть http://127.0.0.1:8000 → Настройки → Внешний вид → «Установить125%». Для нового checkout сначала uv sync --locked и npm ci --prefix frontend. Dev: npm run --prefix frontend dev (5173, controlled proxy). Не подключать текущий UI к чужим test resources.

Изменены frontend styles, App shell appearance/panel/menu presentation, preferences store, Settings, Source name presentation, shared tooltips; добавлены appearance/TooltipLayer helpers, component/browser tests, отдельные UI harness/gallery/evidence и UX/design/checkpoint/changelog. Backend/API/dependencies не менялись.

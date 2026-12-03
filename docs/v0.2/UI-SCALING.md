# UI Scaling & Readability — v0.2 amendment

Запрос владельца: повысить читаемость до release commit, сохранив DataOps Console, палитру, компоновку, API и backend. Release commit/tag/push запрещены до повторной визуальной проверки владельцем.

## Аудит до изменения
Body14px; auxiliary10–12px; table12px; h1/h2 24/18px; icons12–24px; buttons36px (compact30), inputs38px (32), rows44px (32), tabs36px (32). Header50px, Activity52px, Status26px с текстом10px; Output text12px/select11px и26px height; context menu12px. Line-height большинства controls наследовал normal, paragraph1.6. Native title tooltips не управляются design tokens. Explorer280px/Output200px. Результат: мелкие подписи, иконки, технические значения и несогласованные размеры.

## План
1. Централизовать typography/icon/shell/density tokens и перевести геометрию в rem.
2. Preferences: scale90/100/110/125/150 (default100), density compact/standard/comfortable, backward-compatible merge; immediate apply/reset.
3. Масштабировать панели/drag bounds в логических единицах; адаптивность по effective CSS viewport, scroll для таблиц/диалогов, доступные действия.
4. Frontend regression/build, browser проверка масштаба/preferences/panels/CRUD/check, screenshots8screens×2themes×3scales на6viewport; осмотр actual images и исправления.
5. Обновить UX/design/checkpoint. Backend regression не повторять; hashes backend проверить относительно baseline.

## Целевые токены при100%/standard
Body16px, auxiliary14px, table15px, headings28/20px; main icons22/nav24px; button40/input42/row46/tab40px; header56/activity60px. Border hairlines остаются1CSSpx. Плотность не изменяет шрифты или scale. Root font relative to browser default; browser zoom не блокируется. CSS viewport и deviceScaleFactor различаются.

Статус: IMPLEMENTED / CHECKED, ожидает повторной визуальной проверки владельцем. Evidence: tests/ui_scaling/. Старые acceptance evidence сохраняются, но финальная визуальная проверка владельцем этой поправки ещё ожидается.

## Реализация и UX

Preferences сохраняют scale в существующем dfm-ui-v2, legacy record без scale получает100%. Плотность comfortable добавлена без переименования прежних значений. Тема/scale/density/reset находятся в «Внешний вид», кнопка «Установить125%» доступна отдельно. Применение immediate; пользовательский browser zoom не перехватывается.

Геометрия в rem. Root font-size: calc(100% * --ui-scale); default100% соответствует16CSSpx при browser default16. Все typography tokens, Lucide размеры через CSS, меню, native dialogs, controls и панельные размеры используют эту систему. Native select сохраняет платформенное поведение; его текст/поле наследуют tokens. Icon/nav/source tooltips перенесены в один portal и масштабируются; текст React-escaped.

Explorer/Output width/height сохраняются в логических единицах при100%, старые значения не теряются. Pointer delta делится на actual root-rem factor; keyboard resize меняет logical10. При достижении effective viewport1050 Explorer становится overlay и по умолчанию закрывается, Output ограничен45dvh; sidebar можно открыть/закрыть без потери workspace. Effective viewport — innerWidth/(computed root font/16), без device/user-agent проверок. Плотность не уменьшает font-size.

Диалоги max-height100dvh−2rem и overflow:auto; form actions/heading wrap, table имеет собственную двухосную прокрутку и sticky actions; узкая форма переходит в одну колонку. Длинное имя — ellipsis плюс полный масштабируемый tooltip.

## Проверенные размеры плотности при100%
| Плотность | Button | Input | Row token | Tab | Page spacing |
|---|---:|---:|---:|---:|---:|
| Компактная |36|38|40|36|16|
| Стандартная |40|42|46|40|24|
| Комфортная |44|46|54|44|28|

Text16/aux14/table15 сохраняются во всех плотностях. Row token — minimum; border/content дают фактическую standard row47px. Measured values по scale — tests/ui_scaling/visual-summary.json.

Финальная адресная проверка popup: фиксированное меню ограничено viewport и открывается вверх, если снизу недостаточно места; toggle остаётся доступен, выбор команды закрывает menu. Full-matrix screenshots закрытого меню не перезаписывались после этой адресной правки.

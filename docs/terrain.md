# Рельеф Атбасара и долина Жабая

Скачайте один HTML-файл и откройте его в браузере. После скачивания карта работает без интернета. [Скачать автономную модель](https://github.com/aliergali008-web/traceatbasar/raw/refs/tags/v0.4.0/docs/atbasar-3d.html)

1. Включите **План**. Найдите метку Атбасара и проследите русло Жабая. Нажмите на план, чтобы прочитать высоту выбранного узла в метрах EGM2008. Цвет поверхности соответствует шкале под картой.
2. Раскройте **Профиль поверхности с запада на восток**. Пунктир А–Б на плане отмечает ряд сетки, ближайший к метке города. По графику можно увидеть, на каком расстоянии от западного края начинается понижение долины.
3. Переключитесь на **Объёмный вид**. Поверните модель стрелками или перетащите её мышью. Кнопка **Сбросить** возвращает исходный ракурс. Высота по вертикали увеличена в десять раз для обозримости склонов.

На разрезе А–Б западный край имеет отметку 322,3 м EGM2008. Через 7,44 км от него профиль достигает минимума 273,7 м и к восточному краю поднимается до 290,3 м. Это отметки поверхности на выбранной линии.

Метка Атбасара обозначает населённый пункт. Наблюдения гидропоста № 11433 вынесены в отдельный блок ниже карты. Высоты поверхности даны относительно геоида EGM2008, а отметки поста — в Балтийской системе высот (БС). Для совмещения нужна местная геодезическая связь систем высот. Для реконструкции затопления дополнительно нужны уровни воды вдоль русла и сведения о сооружениях на дату паводка.

## Откуда взята поверхность

Использован тайл N51 E068 версии 01 продукта Copernicus DEM GLO-30 Public. Это цифровая модель поверхности, включающая растительность и застройку. Исходный продукт имеет номинальный шаг около 30 м. [Описание и DOI набора](https://doi.org/10.5270/ESA-c5d3d65) · [Карточка Copernicus](https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM) · [Метаданные тайла](https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N51_00_E068_00_DEM/Copernicus_DSM_10_N51_00_E068_00.xml)

Сетка просмотра содержит 94 × 85 узлов через 120 м в WGS 84 / UTM zone 42N (EPSG:32642). Координаты крайних **центров** по востоку составляют 449 640–460 800 м, по северу — 5 735 640–5 745 720 м. Расстояние между крайними узлами составляет 11,16 × 10,08 км. Строки файла идут от севера к югу. Для каждого узла скрипт находит ближайший пиксель исходного растра и округляет высоту до 0,1 м.

В STL координаты отсчитываются от юго-западного угла сетки. Нижняя отметка поверхности принята за ноль, а для каждой вершины вычислено Z = 10 × (высота − минимум). Плоское основание замыкает тело на Z = −120 в локальных координатах модели. Основание добавлено для отображения сетки как объёмного тела. [STL](atbasar-terrain.stl) · [План и профиль в PNG](terrain-preview.png)

При распространении производных материалов сохраняйте уведомления об источнике и ответственности из статьи 6(b–c) лицензии. Пункты 6(d–e) охватывают представление работ публике и передачу этих обязательств последующим пользователям. [Лицензия Copernicus WorldDEM-30, статья 6](https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N51_00_E068_00_DEM/INFO/eula_F.pdf)

> produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved

> The organisations in charge of the Copernicus programme by law or by delegation do not incur any liability for any use of the Copernicus WorldDEM-30

## Город и река

Слой ориентиров получен из OpenStreetMap в прямоугольнике 68,27–68,43° в. д., 51,77–51,86° с. ш. Современная линия передаёт положение основного русла по карте. В выгрузку для показа вошли только отрезки с именем «Жабай» и ролью `main_stream` в отношении реки. Их обрезали по границе прямоугольника, соединили и перевели в EPSG:32642. Слой доступен для повторного использования по ODbL 1.0. © OpenStreetMap contributors. [Готовые координаты и метаданные](overlay-data.js) · [Условия атрибуции](https://www.openstreetmap.org/copyright) · [Лицензия ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)

| Объект | Исходные записи OSM |
| --- | --- |
| Атбасар, 51,8097369° с. ш., 68,3573356° в. д. | [Узел 303913171, версия 32](https://www.openstreetmap.org/node/303913171/history/32) |
| Жабай, основное русло | [Отношение 5341558, версия 9](https://www.openstreetmap.org/relation/5341558/history/9) |
| Четыре участка русла | [27672919 v10](https://www.openstreetmap.org/way/27672919/history/10), [295150944 v3](https://www.openstreetmap.org/way/295150944/history/3), [365243336 v4](https://www.openstreetmap.org/way/365243336/history/4), [365243338 v11](https://www.openstreetmap.org/way/365243338/history/11) |

## Как повторить сборку

Выполняйте команды из корня репозитория. Потребуются Python 3.12, uv и curl. Скрипт подготовки поверхности проверяет SHA-256 исходного GeoTIFF перед чтением.

```bash
mkdir -p /tmp/trace-atbasar-input
tile=Copernicus_DSM_COG_10_N51_00_E068_00_DEM
curl -fL "https://copernicus-dem-30m.s3.amazonaws.com/$tile/$tile.tif" \
  -o /tmp/trace-atbasar-input/terrain.tif
uv run --locked python scripts/prepare_atbasar_terrain.py \
  /tmp/trace-atbasar-input/terrain.tif docs/terrain-data.js
```

Для точного воспроизведения слоя ориентиров нужен сохранённый XML с SHA-256 `d637f526777bb59d36d96f31bc3897852cb89d4a8a1e6f883552bb03c9da7fb1`. Официальный API возвращает текущую выгрузку, поэтому при повторной загрузке содержимое и контрольная сумма могут измениться. Для воспроизведения опубликованного вида используйте включённый в репозиторий `docs/overlay-data.js`. Для построения слоя из актуальной карты выполните следующие команды.

```bash
curl -fL 'https://api.openstreetmap.org/api/0.6/map?bbox=68.27,51.77,68.43,51.86' \
  -o /tmp/trace-atbasar-input/atbasar.osm
uv run --locked python scripts/prepare_atbasar_context.py \
  /tmp/trace-atbasar-input/atbasar.osm docs/overlay-data.js
```

Соберите STL, изображение плана с профилем и автономную страницу в указанном порядке. Скрипт упаковки встраивает в HTML стили, JavaScript, оба слоя данных и изображение.

```bash
uv run --locked python scripts/terrain_mesh.py --input docs/terrain-data.js \
  --output docs/atbasar-terrain.stl --exaggeration 10
uv run --locked --with 'matplotlib==3.10.8' python scripts/terrain_poster.py docs/terrain-preview.png
uv run --locked python scripts/pack_terrain_view.py docs/atbasar-3d.html
```

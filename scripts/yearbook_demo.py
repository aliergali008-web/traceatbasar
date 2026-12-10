"""Render the checked 2017 yearbook CSV as a self-contained Russian viewer."""

import argparse
import csv
import hashlib
from datetime import date, timedelta
from decimal import Decimal
from html import escape
from io import StringIO
from pathlib import Path
from string import Template

# Digest of the complete, deterministic CSV emitted by yearbook_2017 for the checked PDF.
CSV_SHA256 = "83a70f3e0f5fbbb912ece5f5b7c7143acc83d8b0fa37cdf80c604e4c9198defc"
PDF_SHA256 = "f37bafd7f72dce428050723ed58cc0ed95844ae7d97b6d982e7c28d0170de334"
MONTHS = {3: "марта", 4: "апреля", 5: "мая"}


def day_label(day: date) -> str:
    return f"{day.day} {MONTHS[day.month]}"


def render(source: Path) -> str:
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != CSV_SHA256:
        raise ValueError("CSV отличается от проверенной выписки. Создайте CSV через yearbook_2017.")
    rows = list(csv.DictReader(StringIO(data.decode("utf-8"))))
    if any(r["source_sha256"] != PDF_SHA256 or r["source_pdf_page"] != "45" for r in rows):
        raise ValueError("Неверная ссылка на исходный PDF или страницу.")
    dates = [date.fromisoformat(r["date"]) for r in rows]
    if dates != [date(2017, 3, 25) + timedelta(days=i) for i in range(42)]:
        raise ValueError("Expected 42 ordered daily records, 25 March through 5 May 2017.")
    peaks = [i for i, r in enumerate(rows) if r["annual_max_observed_cm"].strip()]
    if len(peaks) != 1:
        raise ValueError("Expected one annual maximum.")
    peak = peaks[0]
    means = [int(r["daily_mean_cm"]) for r in rows]
    maximum = int(rows[peak]["annual_max_observed_cm"])
    if (dates[peak], means[peak], maximum) != (date(2017, 4, 17), 886, 912):
        raise ValueError("Peak records differ from checked 2017 yearbook.")
    for row, mean in zip(rows, means, strict=True):
        if row["station_id"] != "11433" or Decimal(row["gauge_zero_m_bs"]) != Decimal("270.48"):
            raise ValueError("Unexpected gauge or datum.")
        if Decimal(row["daily_mean_m_bs"]) != Decimal("270.48") + Decimal(mean) / 100:
            raise ValueError("Inconsistent elevation.")
    left, right, top, bottom = 48, 808, 24, 244

    def x(i: int) -> float:
        return left + i * (right - left) / (len(rows) - 1)

    def y(cm: int) -> float:
        return bottom - cm * (bottom - top) / 1000

    chart = []
    for cm in range(0, 1001, 200):
        chart.append(
            f'<path class="grid" d="M{left} {y(cm)}H{right}"/>'
            f'<text x="38" y="{y(cm) + 5}" text-anchor="end">{cm}</text>'
        )
    for i in [0, 7, 14, 21, 28, 35, 41]:
        anchor = "end" if i == 41 else "middle"
        chart.append(f'<text x="{x(i):.2f}" y="272" text-anchor="{anchor}">{dates[i]:%d.%m}</text>')
    points = " ".join(f"{x(i):.2f},{y(cm):.2f}" for i, cm in enumerate(means))
    px, py = x(peak), y(maximum)
    chart.append(
        f'<polygon points="{left},{bottom} {points} {right},{bottom}" fill="#e2f3ef" '
        'opacity=".72"/>' + f'<polyline points="{points}" fill="none" '
        'stroke="#006e63" stroke-width="3"/>'
    )
    for i, cm in enumerate(means):
        chart.append(f'<circle cx="{x(i):.2f}" cy="{y(cm):.2f}" r="2.8" fill="#006e63"/>')
    chart.append(
        f'<path fill="#993b1b" d="M{px} {py - 7}l6 10h-12z"/>'
        f'<text class="peak" x="{px + 10}" y="{py - 3}">{maximum} см</text>'
    )
    table, options = [], []
    for i, (row, day, cm) in enumerate(zip(rows, dates, means, strict=True)):
        elevation = f"{Decimal(row['daily_mean_m_bs']):.2f}".replace(".", ",")
        label = day_label(day)
        mark = str(maximum) if i == peak else "—"
        table.append(
            f'<tr data-x="{x(i):.2f}" data-y="{y(cm):.2f}"><th scope="row">'
            f"{label}</th><td>{cm}</td><td>{elevation}</td><td>{mark}</td>"
            f"<td>{escape(row['source_cell'])}</td></tr>"
        )
        options.append(f'<option value="{i}"{" selected" if i == peak else ""}>{label}</option>')
    return PAGE.substitute(
        chart="".join(chart),
        table="".join(table),
        options="".join(options),
        px=f"{px:.2f}",
        my=f"{y(means[peak]):.2f}",
        sha=escape(rows[0]["source_sha256"]),
    )


PAGE = Template("""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Гидрограф Жабая · TRACE ATBASAR</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f6f3;color:#17352f;font:16px/1.5 system-ui,sans-serif}
main{max-width:1000px;margin:auto;padding:28px 24px 48px}header{border-bottom:1px solid #bccbc4;
display:flex;align-items:center;justify-content:space-between;padding-bottom:12px;gap:14px;flex-wrap:wrap}
header strong{letter-spacing:.12em;font-size:.86rem}header span,footer{color:#456056;font-size:.88rem}
h1{font-family:Georgia,serif;font-size:clamp(2rem,5vw,3.4rem);line-height:1.12;margin:.62em 0 .1em}
h2{font-size:1.18rem;margin:0 0 .6rem}p{margin:.3rem 0 .9rem}
section{background:white;border:1px solid #cad6cf;border-radius:12px;margin:20px 0;padding:22px}
figure{margin:0}.scroll{overflow:auto}svg{display:block;width:100%;min-width:540px}
svg text{font:14px system-ui,sans-serif;fill:#415b54}.grid{stroke:#d8e3dd;stroke-width:1}
svg .peak{fill:#8f3216;font-weight:bold}.legend{display:flex;gap:18px;flex-wrap:wrap;font-size:.92rem}
.mean{color:#006e63}.annual{color:#993b1b}label{font-weight:650}
select{font:inherit;padding:5px 8px;border:1px solid #748c80;border-radius:5px;background:white;color:inherit}
.controls{border-top:1px solid #c9d7ce;padding-top:14px;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
output{display:block;margin-top:9px;font-variant-numeric:tabular-nums}
details{margin-top:18px}summary{cursor:pointer;font-weight:650;padding:5px 0}
table{width:100%;border-collapse:collapse;font-size:.9rem;font-variant-numeric:tabular-nums}
th,td{text-align:right;border-bottom:1px solid #d6e0da;padding:7px}tr>*:first-child{text-align:left}
tbody th{font-weight:500}tr.current{background:#e3f2eb}footer{border-top:1px solid #bccbc4;padding-top:15px}
code{overflow-wrap:anywhere}button,select,summary{touch-action:manipulation}
:focus-visible{outline:3px solid #956000;outline-offset:3px}
@media(max-width:600px){main{padding:15px 12px}section{padding:14px}table{min-width:500px}}
</style><main><header><strong>TRACE ATBASAR</strong><span>Гидропост № 11433 · Атбасар</span></header>
<h1>Уровень Жабая весной 2017 года</h1><p>25 марта — 5 мая · 42 дня наблюдений</p>
<section><h2>Гидрограф у города Атбасара</h2><p>Уровень воды, см над нулём поста</p>
<figure><div class="legend"><span class="mean">● Среднесуточный уровень</span>
<span class="annual">▲ Высший наблюдённый уровень за год</span></div>
<div class="scroll"><svg id="chart" viewBox="0 0 830 285" role="img" aria-labelledby="ct cd">
<title id="ct">Уровень воды в Жабае по дням</title><desc id="cd">17 апреля средний уровень
составил 886 см, высший наблюдённый за год — 912 см. Все значения приведены в таблице.</desc>
$chart<circle id="cursor" cx="$px" cy="$my" r="5.8" stroke="#006e63" stroke-width="3" fill="white"/>
</svg></div></figure><div class="controls"><label for="day">Дата наблюдения</label>
<select id="day">$options</select></div><output id="reading" for="day" aria-live="polite"></output>
<details><summary>Таблица наблюдений за 42 дня</summary><div class="scroll"><table>
<thead><tr><th>Дата</th><th>Среднее, см</th><th>Среднее, м БС</th><th>Высший за год, см</th>
<th>Ячейка источника</th></tr></thead><tbody>$table</tbody></table></div></details></section>
<h2>Как читать данные</h2><p>Ноль поста — 270,48 м в Балтийской системе высот (БС).
Чтобы получить отметку воды в метрах БС, к нулю поста прибавляют уровень, переведённый в метры.
Наблюдения описывают уровень в створе поста. Для определения границ затопления нужны
дополнительные пространственные данные.</p>
<footer><strong>Источник</strong> · Казгидромет, гидрологический ежегодник по бассейну Есиля
за 2017 год, таблица 1.2, с. 45 PDF. В таблице сохранены исходные обозначения ячеек.
<details><summary>Контрольная сумма исходного PDF</summary><code>SHA-256 $sha</code></details>
<p>Для локальной технической демонстрации. Перед распространением выписки следует уточнить права
на использование исходных данных.</p></footer></main>
<script>
const day=document.querySelector('#day'), rows=Array.from(document.querySelectorAll('tbody tr'));
const chart=document.querySelector('#chart'), cursor=document.querySelector('#cursor');
function show(){
  const row=rows[Number(day.value)], c=row.cells;
  rows.forEach(r=>r.classList.toggle('current',r===row));
  cursor.setAttribute('cx',row.dataset.x);
  cursor.setAttribute('cy',row.dataset.y);
  const peak=c[3].textContent==='—'?'':' Высший за год — '+c[3].textContent+' см.';
  document.querySelector('#reading').textContent=c[0].textContent+' · Среднесуточный уровень — '
    +c[1].textContent+' см ('+c[2].textContent+' м БС).'+peak;
}
day.addEventListener('change',show);
chart.addEventListener('click',event=>{
  const point=new DOMPoint(event.clientX,event.clientY).matrixTransform(chart.getScreenCTM().inverse());
  if(point.x<48 || point.x>809 || point.y<17 || point.y>246)return;
  day.value=String(rows.reduce((best,row,i)=>Math.abs(Number(row.dataset.x)-point.x)
    <Math.abs(Number(rows[best].dataset.x)-point.x)?i:best,0));
  show();
});
show();
</script></html>
""")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("html", type=Path)
    args = parser.parse_args()
    try:
        html = render(args.csv)
        with args.html.open("x", encoding="utf-8") as stream:
            stream.write(html)
    except FileExistsError:
        parser.exit(1, "Укажите новый путь для HTML: выходной файл уже существует.\n")
    except (ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")

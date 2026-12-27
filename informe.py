"""Informe autónomo para abrir directamente desde el disco."""

from html import escape


def fila(evento):
    nivel = evento["nivel"]
    valor = evento["puntuacion"]
    puntuacion = "—" if valor is None else f"{valor:.4f}"
    marca = "atipico" if evento["atipico"] else ""
    etiqueta = "Atípico" if marca else ""
    return f"""
    <tr data-nivel="{nivel}" class="{marca}">
      <td>{evento["primera_linea"]}</td><td><span class="tipo {nivel}">{nivel}</span></td>
      <td><code>{escape(evento["ejemplo"])}</code></td>
      <td>{evento["cantidad"]}</td><td>{puntuacion} <strong>{etiqueta}</strong></td>
    </tr>"""


def generar_html(datos, nombre):
    niveles = datos["niveles"]
    errores = niveles["ERROR"] + niveles["CRITICO"]
    atipicos = "—" if datos["ia_omitida"] else datos["atipicos"]
    nota = datos["ia_omitida"] or (
        f"Isolation Forest marca como atípicos los patrones con puntuación ≥ {datos['umbral']:.2f}. "
        "La rareza por sí sola no indica un fallo."
    )
    opciones = "".join(
        f'<option value="{n}">{n} ({v})</option>' for n, v in niveles.items() if v
    )
    filas = "".join(map(fila, datos["eventos"]))
    return f"""<!doctype html>
<html lang="es"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Análisis de logs · {escape(nombre)}</title>
<style>
{ESTILO}
</style>
<main>
<header><div>ANÁLISIS DE LOGS</div><h1>{escape(nombre)}</h1></header>
<section aria-label="Resumen">
<article>Eventos<b>{datos["total"]}</b></article>
<article>Errores y críticos<b class="ERROR">{errores}</b></article>
<article>Avisos<b class="AVISO">{niveles["AVISO"]}</b></article>
<article>Eventos atípicos<b class="ia">{atipicos}</b></article>
</section>
<p>{nota}</p>
<h2>Patrones <small id="cuenta" aria-live="polite">{datos["patrones"]} de {datos["patrones"]}</small></h2>
<div class="controles">
<input id="buscar" type="search" aria-label="Buscar en los ejemplos" placeholder="Buscar en los ejemplos…">
<select id="nivel" aria-label="Nivel"><option value="">Todos los niveles</option>{opciones}</select>
<label><input id="ia" type="checkbox" {"disabled" if datos["ia_omitida"] else ""}> Solo atípicos</label>
</div>
<div class="tabla"><table>
<thead><tr><th>1.ª línea</th><th>Nivel</th><th>Ejemplo</th><th>Veces</th><th>Rareza IA</th></tr></thead>
<tbody>{filas}</tbody>
</table></div>
<p id="vacio" hidden>No hay patrones que coincidan con estos filtros.</p>
<footer>Cada fila agrupa mensajes similares y muestra un ejemplo de hasta 300 caracteres.
Revisa el contenido sensible antes de compartir este informe.</footer>
</main>
<script>
{FILTROS}
</script>
</html>"""


FILTROS = """
const buscar = document.getElementById('buscar');
const nivel = document.getElementById('nivel');
const ia = document.getElementById('ia');
const filas = document.querySelectorAll('tbody tr');
function filtrar() {
  const texto = buscar.value.trim().toLowerCase();
  let total = 0;
  for (const fila of filas) {
    fila.hidden = (nivel.value && fila.dataset.nivel !== nivel.value)
      || (ia.checked && !fila.classList.contains('atipico'))
      || !fila.cells[2].textContent.toLowerCase().includes(texto);
    if (!fila.hidden) total++;
  }
  document.getElementById('cuenta').textContent = total + ' de ' + filas.length;
  document.getElementById('vacio').hidden = total > 0;
}
document.addEventListener('input', filtrar);
"""

ESTILO = """
*{box-sizing:border-box}
body{margin:0;background:#f5f7fa;color:#172942;font:15px/1.5 system-ui,sans-serif}
main{max-width:1180px;margin:auto;padding:44px 4%}
header div{font-weight:750;letter-spacing:.16em;font-size:12px;color:#096959}
h1{font-size:clamp(25px,4vw,38px);margin:4px 0 24px;overflow-wrap:anywhere}
section{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}
article,.tabla,input,select{background:white;border:1px solid #d6dee6;border-radius:10px}
article{padding:16px 20px;font-size:14px;font-weight:550;color:#526079}
b{display:block;font-size:32px;color:#172942;font-variant-numeric:tabular-nums}
.ERROR,.CRITICO{color:#b42b3b}.AVISO{color:#965000}.ia,strong{color:#5944ab}.INFO{color:#096959}
p,footer,small{color:#526079;font-size:14px;font-weight:400}
h2{margin:32px 0 14px;font-size:21px}small{margin-left:8px}
.controles{display:flex;align-items:center;flex-wrap:wrap;gap:14px;margin:0 0 16px}
input,select{font:inherit;color:inherit;padding:9px 12px;accent-color:#5944ab}
input[type=search]{flex:1;min-width:170px}
.tabla{overflow:auto}table{border-collapse:collapse;width:100%;text-align:left;font-size:14px}
th,td{padding:13px 15px;border-bottom:1px solid #e3e9ee;font-variant-numeric:tabular-nums}
th{background:#edf1f6;white-space:nowrap;color:#45566e}
td:nth-child(3){width:100%;min-width:250px;overflow-wrap:anywhere}
td:last-child{white-space:nowrap}tr:last-child td{border:0}
.tipo{font-size:12px;font-weight:750}
code{font:13px/1.6 ui-monospace,monospace}strong{font-size:12px;margin-left:4px}
footer{margin-top:20px}
@media(max-width:710px){section{grid-template-columns:1fr 1fr}main{padding-top:24px}
article{padding:12px}input[type=search]{flex-basis:100%}th,td{padding:10px}}
"""

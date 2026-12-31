# Formato de contenido-AAAA-MM-DD.json

Claude escribe este archivo cada mañana. El diseño lo pone `plantilla/informe.html`; acá va solo contenido, en inglés. Es texto: no lleva HTML. Lo único que se interpreta es `**negrita**`.

Antes de publicarlo se revisa así, y si hay algún problema no arma nada y dice cuál es:

```bash
python scripts/armar_informe.py --estricto contenido-AAAA-MM-DD.json informe.html
```

| Campo | Qué va |
|---|---|
| `fecha` | Fecha de hoy en Buenos Aires, `AAAA-MM-DD` |
| `titular` | El titular del día. El título de la página es siempre "Market Brief" |
| `bajada` | Una o dos oraciones (opcional) |
| `caso_datos` | `A`, `B` o `C`, según el estado de `market_data.json` |
| `aviso_datos` | Advertencia visible arriba. Obligatoria en B y C; no va en A |
| `nota_tablero` | Aclaraciones sobre alguna cifra del tablero (opcional) |
| `cierres_verificados` | Solo en B y C. Lista de `nombre`, `ultimo`, `variacion`, `fecha`, `fuente`, todos texto |
| `bloques` | Las noticias, de la más a la menos relevante. La primera sale abierta |
| `datos_a_seguir` | De 6 a 8. Si un dato no se verificó, no va |
| `calendario` | Solo los próximos 5 días de lunes a viernes, contando hoy |
| `tesis` | De 4 a 6 |
| `datos_faltantes` | Lista de `dato` y `motivo` |

**Cada bloque:** `tema` (la sección, por ejemplo `Rates`), `titulo`, `resumen` (2 o 3 líneas con la cifra clave), `cuerpo` (lista de párrafos; el último cuenta qué puede generar a varios días vista), `fuentes` (lista de `nombre` y `url`) y `grafico` (opcional).

**Cada gráfico:** `tipo` (`barras` o `linea`), `titulo`, `unidad` (por ejemplo `%`), `datos` (lista de `etiqueta` y `valor` numérico), `fuente` y `nota` (opcional).

**Cada dato a seguir:** `nombre`, `valor` (texto, como `"628 bp"`), `variacion` (número) y `unidad` de la variación: `bp` para tasas y riesgo país, `%` para precios. La variación es la del día; si se compara contra otra cosa, va `contra`, corto y en inglés (por ejemplo `"vs Nov"`).

**Cada evento:** `fecha`, `hora` (`HH:MM` de Buenos Aires; se omite si no tiene), `evento` e `importancia` (`alta`, `media` o `baja`).

**Cada tesis:** `titulo`, `estado` (`abierta`, `confirmada` o `rota`) y `nota` (qué cambió hoy).

## Cómo leer `market_data.json`

- **Futuros** (WTI, Brent, oro, cobre, soja): `contrato` dice qué vencimiento es (`BZH27` es Brent de marzo de 2027). `var_dia` y `var_5_ruedas` comparan ese mismo contrato, por eso pueden no coincidir con la resta de los cierres que se publicaron ayer. `var_ytd` usa la serie continua, como los medios. Si en vez de `contrato` viene `nota`, la variación puede incluir un cambio de vencimiento: verificala antes de contarla.
- **Treasury 13-week**: es rendimiento, no tasa de descuento. Se puede restar de los otros plazos.

## Distancia a la banda cambiaria

El porcentaje cambia según contra qué se divide. Usá siempre esta forma, con el dólar mayorista como base: `techo / dólar − 1`, y se escribe "the ceiling is 24.6% above the wholesale dollar". Nunca "the dollar is 24.6% below the ceiling": con ese mismo ejemplo, el dólar está 19.8% por debajo (`1 − dólar / techo`).

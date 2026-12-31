# Market Brief — automatización

Todo corre en los servidores de GitHub, gratis y sin depender de que tu computadora esté prendida. Tu máquina queda solamente como lugar para editar el código si querés cambiar algo.

## Cómo funciona

```
06:00 ART   GitHub Actions   baja cierres (Yahoo y BYMA) y cinco años de historia de los índices,
                                   y las curvas soberanas (fuentes oficiales)
07:00 ART   Claude           lee esos datos, investiga, publica el informe y escribe el guion en Drive
07:20 ART   GitHub Actions   baja el guion, genera el MP3 y manda los mails
```

Las tres piezas se comunican por archivos, no por conexiones directas. Si una falla, las otras siguen funcionando y se nota enseguida cuál fue.

## Puesta en marcha

### 1. El repositorio

Creá un repositorio **público** en GitHub y subí esta carpeta. Tiene que ser público: en las cuentas gratuitas, las tareas programadas en repositorios privados no corren, y en los públicos los minutos son ilimitados.

### Qué queda visible y qué no

En un repositorio público, además del código, cualquiera puede leer los **registros de ejecución** y descargar los **archivos que una corrida deje guardados**. Por eso el proyecto está armado para que tu contenido nunca toque GitHub:

| Queda visible | No queda visible |
|---|---|
| El código de los scripts | El informe, que vive en su propia página privada |
| La lista de tickers de `config.json` | El guion, que se descarga en la corrida y se borra cuando termina |
| Precios de cierre en `data/market_data.json`, que son públicos de todas formas | El MP3, que se manda por mail y no se guarda |
| Que el proceso existe y a qué hora corre | Las direcciones de los suscriptores, enmascaradas en el log |
| | Las claves, encriptadas en Secrets |

Dos reglas que sostienen eso y conviene no romper: el guion nunca se commitea (está en el `.gitignore`) y el MP3 solo se guarda como archivo descargable si lo pedís a mano con la opción `guardar_audio`, pensada para rescatarlo un día que el mail falle.

### 2. La planilla de suscriptores

Ya está creada en tu Drive, en la carpeta *Informe de mercados*, con las columnas `nombre`, `mail`, `activo`, `notas`. Cargás ahí a quien quieras y el próximo envío la levanta sola. Con `activo` en `no` la persona deja de recibirlo sin que tengas que borrar la fila.

Para que GitHub pueda leerla: **Archivo → Compartir → Publicar en la web → pestaña de suscriptores → formato CSV → Publicar**. Copiá esa URL.

### 3. La carpeta de Drive

La carpeta *Informe de mercados* tiene que quedar compartida como **cualquier persona con el enlace puede ver**. Cada mañana Claude deja ahí dos archivos con la fecha en el nombre:

```
contenido-AAAA-MM-DD.json
guion-AAAA-MM-DD.txt
```

El contenido es solo texto con una estructura fija, explicada en `plantilla/CONTENIDO.md`. El diseño está en `plantilla/informe.html`, y `scripts/armar_informe.py` junta las dos cosas con los cierres del día. Claude usa ese mismo script para la página, así que el link y el adjunto son iguales.

La corrida lee el listado de la carpeta, busca los de hoy y los descarga. Si los de hoy no están, se detiene en vez de mandarte el material de ayer. Copiá el ID de la carpeta: es lo que va después de `/folders/` en su dirección.

### 4. Los Secrets

En el repositorio, **Settings → Secrets and variables → Actions → New repository secret**, cargá estos cinco:

| Secret | Qué va |
|---|---|
| `SMTP_USER` | tu dirección de Gmail |
| `SMTP_PASSWORD` | la contraseña de aplicación de Google, 16 letras |
| `SUSCRIPTORES_CSV_URL` | la URL de la planilla publicada como CSV |
| `DRIVE_FOLDER_ID` | el ID de la carpeta de Drive (lo que va después de `/folders/`) |
| `INFORME_URL` | el link fijo del informe |

La contraseña de aplicación no es la de tu cuenta: se genera en la configuración de seguridad de Google con la verificación en dos pasos activada. Gmail no acepta la contraseña normal por SMTP. Esa clave la cargás vos directamente en GitHub; no hace falta que me la pases ni que quede escrita en ningún archivo.

### 5. Probar

En la pestaña **Actions** del repositorio, cada workflow tiene un botón *Run workflow* para correrlo a mano. El orden para probar es:

1. *Datos de mercado* → tienen que aparecer `data/market_data.json` con los precios y `data/historico_indices.json` con cinco años de cierres de los índices. En los dos vale la misma regla: el último cierre con fecha anterior a hoy en Buenos Aires. También `data/curvas/`, con un archivo por país y `estado.json`: *ok*, *atrasado* (la fuente no publicó), *incompleto* (faltan bonos) o *fallo* (se conserva la última curva). La primera vez, o si se rompe algo, marcá **Reconstruir historia**.
2. *Audio y mail* con la opción **sin audio** tildada → llegan los mails solo con el link.
3. *Audio y mail* completo → llega el mail con el MP3 adjunto.

Si algo falla, el log de cada paso dice exactamente qué pasó.

## Qué llega en el mail

Tres archivos, además del link:

- **El PDF del informe.** Versión simple para leer o archivar: titular, tablero, todas las noticias en texto y, al final, datos a seguir, calendario y tesis. Sin gráficos. Se arma en la corrida con el Chrome que ya traen las máquinas de GitHub.
- **El HTML del informe.** La misma página del link, con las tarjetas desplegables y los gráficos. Se abre con doble clic en cualquier navegador.
- **El MP3 del episodio**, si la corrida lo generó.

Cada uno se puede apagar desde `config.json` con `adjuntar_pdf`, `adjuntar_html` y `adjuntar_audio`. Si entre los tres pasan el límite de 20 MB, el que sobra queda afuera y el mail sale igual: el log dice cuál fue.

## Detalles que conviene saber

**Los horarios no son exactos.** GitHub atrasa las tareas programadas entre cinco y quince minutos cuando hay mucha demanda. Por eso los dos workflows corren con margen: los datos a las 6:15 para el informe de las 7, y la entrega a las 7:20.

**Las tareas se apagan solas si el repositorio queda quieto.** GitHub deshabilita los schedules después de sesenta días sin actividad. Como el workflow de datos hace un commit todos los días, eso no debería pasar nunca; si algún día ves que dejó de correr, es lo primero a mirar.

**El servicio de voces puede rechazar pedidos desde la nube.** Las voces de Microsoft a veces devuelven error cuando el pedido viene de un servidor y no de una computadora personal. Por eso el script cae automáticamente a Piper, que corre offline con un modelo descargado y no depende de nadie. La voz es algo menos natural pero el episodio sale igual. En el log se ve cuál de los dos motores se usó.

**El MP3 queda guardado siete días** como artefacto de la corrida, así que si el mail falla podés bajarlo a mano desde la pestaña Actions.

**La planilla publicada es accesible para quien tenga la URL.** Por eso la URL va como Secret y no escrita en el código. Es razonable para una lista personal; si en algún momento la lista crece o incluye direcciones de terceros que prefieras no exponer, se cambia por una cuenta de servicio de Google y la planilla vuelve a ser privada. Son unos pasos más de configuración y el código cambia poco.

**Los precios son siempre de ruedas terminadas.** A las 6:15 Europa ya está operando, y las materias primas, las monedas y las cripto también. El script descarta el precio del día en curso y se queda con el último cierre completo. El horario de cierre de cada mercado está en `config.json`, en `cierres`.

**Si falta un dato, la corrida de datos queda en rojo.** Pasa cuando una fuente no responde o cuando no actualiza hace más de cinco ruedas (`max_ruedas_atraso`). Los demás precios se guardan igual y el informe sale; el error sirve para que GitHub te avise.

**El Merval sale de BYMA.** El 19/10/2026 MSCI reemplazó a S&P como administrador y el índice arrancó de nuevo en base 100.000. Yahoo dejó de actualizarlo ese día. Para que la variación anual tenga sentido, los cierres anteriores se llevan a la escala nueva.

## Correr las piezas a mano

```bash
pip install -r requirements.txt
python scripts/bajar_datos.py
python scripts/bajar_datos.py --verificar  # falla si falta algún dato
python scripts/bajar_material.py
python scripts/bajar_material.py --listar  # muestra qué archivos ve en la carpeta
python scripts/armar_informe.py
python scripts/armar_pdf.py
python scripts/generar_audio.py            # edge-tts, con Piper de respaldo
python scripts/generar_audio.py --voces    # lista las voces en inglés
python scripts/enviar_mail.py --prueba     # muestra a quién le mandaría, sin enviar
```

En tu PC los secretos salen de un archivo `.env` en la raíz, con una línea por variable. Ese archivo está en el `.gitignore`, así que nunca se sube.

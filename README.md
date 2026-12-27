# Monitor de logs web

Detecta errores HTTP, ráfagas de accesos denegados y patrones inusuales en los registros de una aplicación web. Funciona como proceso independiente y usa la biblioteca estándar de Python. El análisis se ejecuta de forma local.

Hay dos formas de usar el proyecto.

| Herramienta | Cuándo usarla | Resultado |
| --- | --- | --- |
| [monitor.py](monitor.py) | Seguir eventos nuevos en un archivo, en Docker o por entrada estándar | Alertas en terminal, archivo JSONL y webhook HTTPS opcional |
| [analizador.py](analizador.py) | Investigar un archivo o una captura de registros | Resumen por patrón, informe HTML interactivo y exportación JSON |

Necesitas acceso a los registros del servidor. Si la web deja de responder sin generar eventos, usa también una comprobación externa de disponibilidad.

## Prueba en un minuto

Usa Linux con Python 3.10 o posterior. Docker solo es necesario para seguir contenedores.

```bash
git clone https://github.com/7thsense16/monitor-web-logs.git
cd monitor-web-logs
python3 monitor.py - --nombre Demo --alertas alertas-demo.jsonl < ejemplos/web.log
python3 analizador.py ejemplos/web.log --html informe.html --json resumen.json
```

Abre `informe.html` en un navegador. El [ejemplo ficticio](ejemplos/web.log) contiene 32 accesos. En la línea 13, la petición a `/carrito` devuelve 503. En la línea 28, la petición a `/cuenta` devuelve 403. El monitor avisa del error 503 en cuanto lo lee y evalúa la rareza del 403 al terminar el flujo.

El informe permite buscar ejemplos y filtrar por nivel o rareza. El analizador protege las salidas existentes. Al repetir el comando, elige nombres nuevos para los informes.

## Monitoreo continuo

Elige una fuente por proceso. Si sigues varias webs, asigna un nombre y un archivo de alertas distintos a cada una.

```bash
python3 monitor.py /var/log/nginx/access.log --nombre Tienda --alertas alertas-tienda.jsonl
```

Para seguir un contenedor del contexto activo de Docker, usa el nombre del contenedor.

```bash
python3 monitor.py --docker mi-contenedor --nombre Portal --alertas alertas-portal.jsonl
```

El monitor empieza al final del archivo o de la salida del contenedor. Pulsa Ctrl+C para detenerlo. Puedes revisar el historial desde otra terminal con `tail -F alertas-tienda.jsonl`. El archivo de alertas se rota al alcanzar aproximadamente 1 MiB y se conservan hasta tres copias anteriores.

### Cuándo se emite una alerta

| Señal | Condición |
| --- | --- |
| Error o evento crítico | Al procesar el registro, incluidos los HTTP 5xx |
| Errores repetidos | Cinco errores o eventos críticos en 60 segundos |
| Accesos denegados | Diez respuestas HTTP 401 o 403 en 60 segundos |
| Aviso atípico | Un patrón de aviso alcanza el umbral de rareza de 0,60 |
| Fuente interrumpida | Desaparece el archivo o se interrumpe Docker |

Las ventanas usan la hora de lectura. Al reproducir un archivo histórico por entrada estándar, eventos separados en el tiempo pueden procesarse juntos. Las alertas repetidas se silencian durante cinco minutos por categoría y, para errores y críticos, por detalle. Se conservan hasta 256 claves en memoria. Un reinicio borra ese historial.

### Webhook opcional

Proporciona la dirección HTTPS del receptor mediante la variable de entorno `MONITOR_WEBHOOK_URL` y añade `--webhook` al comando. Mantén esa dirección fuera del repositorio. El monitor envía un POST JSON con el mismo resumen que escribe localmente.

```json
{"fecha":"2026-04-10T09:00:12+00:00","sitio":"Tienda","tipo":"ERROR","detalle":"HTTP 503"}
```

El envío usa un hilo separado y una cola de 16 avisos. El cliente no sigue redirecciones ni reintenta envíos fallidos. Si el receptor no está disponible, consulta el archivo local.

## Detección de anomalías

La clasificación de niveles y los umbrales de errores funcionan mediante reglas. [Isolation Forest](bosque.py) evalúa la frecuencia y la estructura de los mensajes agrupados. Usa 100 árboles, una semilla fija y muestras de hasta 256 eventos por árbol. Una puntuación alta indica rareza dentro de la muestra. Conviene revisar el contexto antes de interpretar un aviso como incidente.

El monitor evalúa cada minuto hasta los últimos 500 eventos del lote. Requiere al menos 20 eventos y dos patrones diferentes. Con `--sin-ia` solo se aplican las reglas. El analizador puntual evalúa todos los patrones del archivo y muestra la primera línea de cada uno. Agrupar valores numéricos puede ocultar cambios en métricas como tiempos de respuesta.

## Formatos y privacidad

- Registros de acceso en formatos habituales de Apache y Nginx, texto con niveles como `ERROR` o `WARN`, y JSONL con un objeto por línea.
- En JSONL se leen `level` o `severity`, `message` o `msg`, y `status` o `status_code`. Usa UTF-8.
- Las alertas incluyen el nombre elegido y un detalle resumido. Los informes de análisis puntual sí incluyen ejemplos de los mensajes originales. El enmascaramiento de campos comunes es parcial. Revisa los informes antes de compartirlos.
- Los archivos de logs, las alertas, los informes y los archivos de entorno están excluidos de Git por defecto, salvo el ejemplo ficticio.

## Ejecución en segundo plano

La [plantilla de systemd](ejemplos/monitor-web-logs.service) supone que el proyecto está en `~/monitor-web-logs` y que el usuario puede leer `/var/log/nginx/access.log`. Adapta las rutas y el nombre del sitio antes de instalarla.

```bash
mkdir -p ~/.config/systemd/user
cp ejemplos/monitor-web-logs.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now monitor-web-logs.service
journalctl --user -u monitor-web-logs.service -f
```

Para detenerlo y desactivar el inicio automático, ejecuta `systemctl --user disable --now monitor-web-logs.service`. El servicio de usuario depende de que el gestor de usuario siga activo. Para cubrir periodos sin sesión, configura su persistencia o utiliza un servicio de sistema.

La plantilla solicita un límite del 5 % de un núcleo y 128 MiB de memoria. Estos límites dependen de systemd y cgroups y se aplican únicamente al servicio. El monitor procesa bloques de 64 KiB y regula la lectura a unas 1.000 líneas por segundo. Omite líneas mayores de 8 KiB con un aviso. El exceso de tráfico puede retrasar alertas. Los reinicios, las desconexiones y las rotaciones rápidas pueden causar pérdidas de eventos.

## Pruebas

```bash
python3 -m unittest -v
```

Las pruebas usan datos ficticios y simulan tanto Docker como el receptor HTTPS.

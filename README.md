# Cámaras Trampa

Sistema web para procesar los registros de cámaras trampa: detecta qué eventos tienen fauna,
lee el sello de la cámara (temperatura, fecha, hora, nº de registro), propone la especie con IA,
permite la revisión de un reconocedor experto, aprende de sus correcciones y calcula variables de
biodiversidad (abundancia relativa, ocupación, diversidad, ritmos de actividad, solapamiento).

Se usa desde el navegador. Corre en una PC (o en un servidor) y otras computadoras de la
misma red pueden entrar a revisar.

Es un proyecto abierto: cualquiera puede descargar el programa, entrenarlo con sus fotos y mandar lo que aprendió
para mejorar el **modelo común**.

## Cómo colaborar

1. Descargá la última versión desde **Releases** y entrenala con tus fotos en **🧠 Entrenar**.
2. En *Compartir lo aprendido*, generá tu archivo. No lleva fotos, nombres de archivo, fechas ni lugares.
3. Abrí un **Issue** en este repositorio y adjuntá el archivo `.zip`. Contá de qué región son las fotos y quién las identificó.
4. Si el aporte mejora el acierto, se suma a `modelo/aprendizaje_comun.zip`. Todos lo bajan desde el programa, en *Sumar lo de otros*.

## Qué hace cada paso

| Paso | Qué hace | Cómo |
|---|---|---|
| Sello | Lee temperatura, fecha, hora y nº de registro de la franja negra inferior | OCR (RapidOCR). Si falla, usa la fecha EXIF o la del archivo y lo deja indicado |
| Detección | ¿Hay animal, persona o vehículo? Descarta disparos vacíos | [MegaDetector v5](https://github.com/agentmorris/MegaDetector) |
| Eventos | Agrupa las 3 fotos + el video de cada disparo | Archivos de la misma cámara separados por < 120 s (configurable) |
| Permanencia | Segundos que el animal está visible en el video, y cuándo entra y sale | MegaDetector sobre 1 cuadro por segundo (configurable) |
| Especie | Especie más probable y su % de confianza, más 2 alternativas | [BioCLIP 2](https://huggingface.co/imageomics/bioclip-2) contra la lista de especies del lugar |
| Aprendizaje | Aprende de los eventos revisados, de fotos propias ya identificadas y de los aportes de otras personas | Regresión logística sobre los vectores de BioCLIP 2. Su peso crece con los ejemplos |
| Precisión | Sensibilidad del detector, exactitud por especie, matriz de confusión, calibración del % | Compara la propuesta de la IA con la decisión del experto |
| Análisis | IAR, ocupación ingenua, riqueza, Shannon, Simpson, Pielou, Chao1, curvas de acumulación, relojes de actividad, densidad kernel, solapamiento Δ con IC bootstrap, período diurno/nocturno/crepuscular, temperatura, fase lunar | Mismos métodos que los paquetes `overlap` y `camtrapR` de R |
| Listado de archivos | Una fila por foto o video, también los vacíos, con la especie asignada y si la propuso la IA o la confirmó el experto | Se filtra en pantalla y se descarga en Excel o CSV |
| Exportar | Planilla Excel (eventos, archivos, registros independientes en formato camtrapR, resumen, esfuerzo) y copia de los archivos que valen la pena | Ganado, personas, vehículos y vacíos quedan en la planilla, pero sus imágenes **no** se copian. Los originales nunca se borran |

## Programa para Windows (recomendado)

1. Entrá a la pestaña **Releases** del repositorio y descargá `CamarasTrampa-…-Windows-Instalador.exe`.
2. Ejecutalo (no pide permisos de administrador). Si Windows muestra "Windows protegió su PC", tocá **Más información → Ejecutar de todas formas** (el programa no está firmado digitalmente).
3. Abrí **Cámaras Trampa** desde el escritorio o el menú Inicio. Se abre en su propia ventana.

La **primera vez** que procesa descarga los modelos de IA (~2 GB), así que necesita internet.
Los datos del proyecto (base, vistas previas, modelos, registro de errores) quedan en
`Documentos\CamarasTrampa`. **Para respaldar, copiá esa carpeta.**

Se pueden procesar carpetas de la PC (botón 📁 *Elegir…*) o carpetas de Dropbox por la web (página ☁️ Dropbox).

### Publicar una versión nueva

Cada vez que se crea una etiqueta `vX.Y.Z` (por ejemplo desde *Releases → Draft a new release*), GitHub compila el programa,
lo prueba con una foto de muestra y publica el instalador en esa versión. Se puede lanzar a mano desde
*Actions → Programa para Windows → Run workflow* (el instalador queda como "artifact").


## Instalación con Python (para desarrollo)

Requisitos: **Python 3.10 a 3.13** ([python.org](https://www.python.org/downloads/), en Windows tildar *Add Python to PATH*)
y unos 5 GB libres. Conexión a internet la primera vez (descarga los modelos: ~300 MB MegaDetector y ~1,7 GB BioCLIP 2).

**Windows**: doble clic en `instalar.bat`.  
**Linux / Mac**: `bash instalar.sh`

> Si la PC tiene placa de video NVIDIA, instalar PyTorch con CUDA ([pytorch.org](https://pytorch.org/get-started/locally/))
> acelera el procesamiento entre 10 y 20 veces.

## Uso

**Windows**: doble clic en `iniciar.bat`. **Linux / Mac**: `bash iniciar.sh`.
Se abre el navegador en `http://localhost:8501`.

1. **⚙️ Configuración**: cargar las cámaras (ID, coordenadas, fechas de instalación y retiro) y revisar la lista de especies (`especies.csv`).
2. **📥 Procesar**: indicar la carpeta de la tarjeta o de la campaña (una subcarpeta por cámara).
3. **🔍 Revisar**: confirmar o corregir cada evento. Por defecto se muestran primero los de menor confianza.
4. **🎯 Precisión y entrenamiento**: ver cuánto acierta la IA y re-entrenarla con lo revisado.
5. **📊 Análisis** y **💾 Exportar**.
6. **🧠 Entrenar**: enseñarle con fotos propias y sumar lo aprendido por otras personas.
7. **📋 Listado de archivos**: ver qué se le asignó a cada foto y video, incluidos los que no tenían nada.
8. **❓ Ayuda**: qué hacer en cada caso, y el manual de usuario en PDF.

### Entrenar con fotos propias

En **🧠 Entrenar** se elige una carpeta de fotos con la especie en el **nombre de cada foto**
(tres letras del género y tres del epíteto: `CT4_20221110_0047_Lycgym.JPG`) o en **una subcarpeta por especie**
(nombre común o científico). Los códigos dudosos se muestran para confirmarlos antes de entrenar.
El programa busca el animal en cada foto, aprende de él y muestra cuánto acierta antes y después, medido con fotos
que no usó para aprender. Si aprendió especies que no están en tu lista, avisa y las agrega con un botón. Estas fotos no entran en los registros ni en los análisis.

### Entrenar entre varios

1. Cada persona entrena en su PC y genera su **archivo de aprendizaje** (.zip), que lleva la especie y una descripción
   numérica de cada animal. No lleva fotos, nombres de archivo, fechas ni lugares.
2. Quien coordina suma los archivos en su programa, mira si el acierto mejora y quita el aporte que no convenza.
3. Con *Incluir también lo que sumé de otras personas* genera el archivo común y lo reparte.

Una misma foto nunca se cuenta dos veces. Si dos personas le pusieron especies distintas, cada una conserva la suya.

### Usar otro modelo de especies

En **🧩 Modelo** se elige entre el modelo del programa y uno agregado. Para agregar uno hacen falta un clasificador en formato
ONNX (`.onnx`, una imagen en color como entrada y un puntaje por especie como salida) y la lista de especies (`.txt`, una por
línea, en el mismo orden). El programa le pasa el recorte de cada animal. La página muestra cómo convertir un modelo de PyTorch
o de YOLO y mide cuánto acierta en los eventos ya revisados. No se aceptan `.pt`, `.pkl` ni `.h5`: pueden ejecutar código al abrirse.

### Compartir lo procesado con otra persona (sin fotos)

En **🤝 Compartir** se genera un solo archivo `.camtrap` con las cámaras, los registros y las revisiones. No lleva fotos,
videos ni las rutas de las carpetas. La otra persona lo abre en la misma página de su programa y ya puede ver los registros,
el análisis y la planilla.

- Cada cámara y cada registro tiene un identificador único al azar, así que importar dos veces no duplica, y un archivo más
  nuevo sólo agrega lo que falta y actualiza las revisiones.
- Si las dos personas cargaron la misma cámara por separado, al importar se indica «es la misma» (o se unen después). Si se
  llaman igual ya viene propuesto, salvo que las coordenadas estén a más de 300 m. Los
  disparos que estaban en las dos computadoras se reconocen por nombre, tamaño y hora del archivo y quedan una sola vez.
- Si una revisión no coincide, se muestra antes de importar y se elige cuál queda.
- Antes de importar o de unir cámaras se guarda una copia de la base en la carpeta `respaldos`.

### Tandas grandes (p. ej. 30 GB)

Conviene procesar por línea de comandos y dejarlo corriendo (se puede cortar y retomar, los archivos ya procesados se saltean):

```
venv\Scripts\activate          (Windows)   |   source venv/bin/activate   (Linux/Mac)
python procesar.py "D:\Campaña_2026_12" --subcarpetas
```

Tiempo estimado sin placa de video: ~2 s por foto y ~20–25 s por video de 15 s.

### Usarlo desde otras computadoras de la red

`streamlit run Inicio.py --server.address 0.0.0.0` y entrar desde otra PC a `http://IP-DE-LA-PC:8501`.

## Datos del proyecto

Todo queda en la carpeta `datos_proyecto/` (o la indicada en la variable `CT_WORKSPACE`):
`camaras_trampa.db` (base SQLite), `cache/` (vistas previas livianas para revisar aunque la tarjeta ya no esté conectada),
`entrenamiento.db` (ejemplos de fotos propias y de otras personas)
y `modelo_local.pkl` (el modelo entrenado). **Para respaldar, copiar esa carpeta.**

## Notas de método

- **Registros independientes**: misma especie y cámara separados por más de 1 h (configurable). El intervalo se mide desde el último registro independiente.
- **IAR** = registros independientes / días-cámara × 100.
- **Actividad**: densidad kernel circular von Mises con el ancho de banda de Ridout & Linkie (2009).
  Solapamiento Δ̂1 si la muestra menor tiene < 50 registros y Δ̂4 si tiene 50 o más (Meredith & Ridout). IC 95 % percentil con 200 réplicas bootstrap.
- **Período del día**: crepuscular = ±1 h de amanecer/atardecer, calculados para las coordenadas de las cámaras (hora de Argentina, UTC-3).
- Por defecto los análisis usan **sólo eventos revisados**. Se puede activar una vista preliminar con las predicciones de la IA.
- Los eventos aceptados "en bloque" no cuentan para medir la precisión de la IA.

## Licencia

El programa se distribuye con licencia [GPL-3.0](LICENSE). Usa [MegaDetector](https://github.com/agentmorris/MegaDetector) y
[BioCLIP 2](https://huggingface.co/imageomics/bioclip-2) (ambos MIT), y YOLOv5 (GPL-3.0).

## Estructura

```
Inicio.py                 página de inicio (streamlit run Inicio.py)
pages/                 páginas de la app
core/watermark.py      lectura del sello
core/detector.py       MegaDetector
core/classifier.py     BioCLIP + modelo local entrenable
core/external.py       modelos de especies que agrega el usuario (ONNX)
core/training.py       fotos propias y archivos de aprendizaje para compartir
core/archivos.py       reconoce cada archivo ya procesado por su contenido
core/pipeline.py       procesamiento de archivos, eventos y clasificación
core/analysis.py       métodos de biodiversidad
core/export.py         planilla y copia de archivos
core/share.py          exportar e importar registros sin fotos (archivo .camtrap)
recursos/manual.md     texto de la Ayuda y del manual; el PDF se rehace con herramientas/manual_pdf.py
procesar.py            procesamiento por línea de comandos
especies.csv           lista de especies del lugar (editable)
tests/                 pruebas (python -m pytest tests)
```

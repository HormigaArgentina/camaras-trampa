<!-- Texto único de la página Ayuda y del manual en PDF. Cada «## Título {#tema}» es un tema.
     Después de cambiarlo, volver a generar el PDF: python herramientas/manual_pdf.py -->

## Es la primera vez que lo uso {#primera-vez}

El programa mira las fotos y los videos de las cámaras trampa, aparta los disparos vacíos y propone qué especie hay en cada uno. Vos confirmás o corregís, y con eso arma la planilla y los análisis.

**El recorrido completo son cinco pasos:**

1. **Copiá la tarjeta** a una carpeta de la PC.
2. **📥 Procesar**: elegís esa carpeta y el programa trabaja solo.
3. **🔍 Revisar**: confirmás o corregís la especie de cada disparo.
4. **📊 Análisis**: ves los resultados.
5. **💾 Exportar**: descargás la planilla en Excel.

En la pantalla de **Inicio**, elegí qué querés hacer hoy y el programa te lleva paso a paso. En el menú de la izquierda están las páginas de todos los días. Las demás, como Configuración o Compartir, están en **Más opciones**.

Para empezar hacen falta sólo los pasos 1, 2 y 3. No hay que configurar nada antes: las cámaras se crean solas con el nombre de cada carpeta.

**Para la primera prueba**, usá una carpeta con 20 o 30 fotos. Así ves todo el recorrido en pocos minutos.

**La primera vez que procesás hace falta internet**, porque el programa descarga la inteligencia artificial (unos 2 GB). Después, para procesar carpetas de la PC, ya no hace falta.

El programa nunca borra ni cambia las fotos de tu PC.

## Volví del campo con fotos nuevas {#datos-nuevos}

**1. Copiá las tarjetas a la PC.** Hacé una carpeta por campaña y, adentro, una carpeta por cámara:

```
Campaña 2026-12
    CAM01     (fotos y videos de la cámara 1)
    CAM02     (fotos y videos de la cámara 2)
```

- Usá siempre el mismo nombre para la misma cámara, en todas las campañas.
- Procesá la copia, no la tarjeta. Así queda un respaldo y después podés abrir las fotos originales y ver los videos.
- No importa si dos tarjetas tienen archivos con el mismo nombre: el programa los distingue por su contenido.

**2. Abrí 📥 Procesar** y elegí la carpeta de la campaña con el botón **📁 Elegir…**

**3. Indicá cómo se identifica la cámara.** Si copiaste como en el ejemplo, dejá «Cada subcarpeta es una cámara». Si la carpeta tiene fotos de una sola cámara, elegí «Toda la carpeta es de una cámara» y escribí cuál.

**4. Mirá la tabla.** Tiene que mostrar tus cámaras y cuántos archivos hay en cada una. Si está bien, tocá **▶️ Procesar**.

<!-- imagen: procesar.png | La tabla muestra qué va a procesar antes de empezar -->

**5. Dejalo trabajar.** Tarda unos 3 segundos por foto y 25 por video. Mil fotos llevan cerca de una hora. Podés ir revisando lo que ya está listo. Si cerrás el programa se detiene: para seguir, volvé a elegir la misma carpeta y tocá Procesar.

**6. Cargá las fechas** en ⚙️ Configuración → Cámaras: instalación y retiro. Con eso se calculan los días que trabajó cada cámara. Tocá **Guardar cámaras**.

## Seguir revisando {#revisar}

En **🔍 Revisar** cada recuadro es un **evento**: las fotos y el video de un mismo disparo.

1. Escribí tu nombre en **Revisor/a**, en la barra de la izquierda.
2. Mirá las fotos. Si hace falta, tocá **▶ Ver video** o **🔎 Abrir original**.
3. En **Especie** ya está puesta la propuesta del programa. Si está mal, elegí la correcta. Podés escribir para buscarla.
4. Poné cuántos **individuos** hay.
5. Tocá **✅ Guardar**. El evento sale de la lista de pendientes.

<!-- imagen: revisar.png | Un evento para revisar (imagen de ejemplo) -->

El porcentaje al lado de la especie es cuánta confianza tiene el programa: verde es alta, naranja media y rojo baja. Primero aparecen los más dudosos.

- **No hay ningún animal:** elegí «Vacío».
- **Hay un animal pero no sabés cuál:** elegí «No identificado».
- **No encontrás la especie en la lista:** agregala en ⚙️ Configuración → Lista de especies.
- **Querés ver los que el programa dio por vacíos:** en la barra de la izquierda, agregá «vacio» en «Detector dice».
- **Querés corregir algo ya guardado:** en «Mostrar», elegí «Revisados».

**Para ir más rápido**, abrí **⚡ Acciones masivas**. Podés confirmar todos los vacíos juntos o aceptar las propuestas con mucha confianza. Mirá antes algunos casos, porque se guardan sin que los veas uno por uno.

Las casillas «Pasó por el área focal» y «Permanencia» sirven sólo para calcular densidad. Si no la vas a calcular, dejalas como están.

## Ver resultados {#resultados}

**📊 Análisis** muestra las especies, cuántos registros hay de cada una y a qué hora se mueven. Las pestañas de arriba cambian de tema. Si no necesitás más, con **Resumen** y **Ritmos de actividad** alcanza.

**Se usan sólo los eventos revisados.** Si todavía no revisaste, activá «Incluir eventos sin revisar» en la barra de la izquierda. Sirve para tener una idea, no para informar resultados finales.

**💾 Exportar** arma la planilla. Tocá **Generar planilla Excel** y después **⬇️ Descargar**. En la misma página podés copiar las fotos y los videos que se conservan a otra carpeta, ordenados por cámara y especie.

**📋 Listado de archivos** muestra una fila por cada foto y video, también los vacíos. Sirve para buscar qué se le asignó a un archivo.

| Palabra | Qué quiere decir |
|---|---|
| Evento | Las fotos y el video de un mismo disparo |
| Registro independiente | Un evento separado del anterior de la misma especie y cámara por más de 60 minutos, para no contar varias veces al mismo animal |
| Días-cámara | Cuántos días trabajaron las cámaras, sumadas |
| IAR | Índice de abundancia relativa: registros independientes cada 100 días-cámara |
| Solapamiento | Cuánto coinciden los horarios de dos especies: 0 es nada y 1 es todo |
| Densidad (REST) | Animales por hectárea. Necesita el área focal de cada cámara, en m², que se carga en ⚙️ Configuración → Cámaras |

## Entrenar el modelo {#ensenar}

El programa mejora con tus correcciones. Hay dos formas de enseñarle, y para las dos hacen falta ejemplos de al menos dos especies.

**Con lo que ya revisaste.** Abrí **🎯 Precisión y entrenamiento** y tocá **Re-entrenar con lo revisado**. Conviene hacerlo cada tanto, por ejemplo después de cada campaña.

**Con fotos viejas ya identificadas.** Abrí **🧠 Entrenar** y elegí la carpeta. La especie tiene que estar:

- en el nombre de una carpeta por especie, por ejemplo `Carpincho`,
- o en el nombre de cada foto, con tres letras del género y tres de la especie, por ejemplo `CAM01_0047_Hydhyd.JPG`.

Revisá la tabla, sobre todo lo marcado con ⚠️, y tocá **🧠 Aprender de estas fotos**. Estas fotos no entran en los registros ni en los análisis.

Al terminar, la página muestra cuánto acierta antes y después de aprender. Si avisa que aprendió especies que no están en tu lista, agregalas con el botón: si no, no las va a proponer.

**🧩 Modelo** es para quien ya tiene otro modelo de reconocimiento y quiere usarlo. Si no es tu caso, no hace falta que entres.

## Compartir con alguien {#compartir}

**Los registros, sin las fotos.** Abrí **🤝 Compartir**, escribí tu nombre, elegí las cámaras y tocá **📤 Crear archivo**. Mandá ese archivo por mail o WhatsApp. La otra persona lo abre en la pestaña **📥 Importar** de la misma página.

- Si no querés que se sepa dónde están las cámaras, desmarcá «Incluir las coordenadas» antes de crear el archivo.
- Importar dos veces el mismo archivo no duplica nada.

**Lo que aprendió el programa.** Abrí **🧠 Entrenar** → **📤 Compartir lo aprendido**. El archivo no lleva fotos, fechas ni lugares.

**La planilla.** Se descarga en **💾 Exportar** y se abre con Excel, sin necesidad del programa.

## Algo no me sale {#problemas}

**No encuentra fotos en la carpeta.** Fijate si elegiste bien entre «Cada subcarpeta es una cámara» y «Toda la carpeta es de una cámara».

**No deja procesar y dice 0 archivos por procesar.** Esa carpeta ya está procesada. Seguí en 🔍 Revisar.

**Moví la carpeta de las fotos.** Volvé a elegirla en 📥 Procesar y tocá Procesar. El programa reconoce los archivos, no los repite y conserva lo que ya revisaste.

**Dice que los archivos ya estaban cargados en otra cámara.** Son las mismas fotos que ya procesaste con ese otro nombre. Quedan en esa cámara y no se repiten. Si la cámara cambió de nombre, unilas en 🤝 Compartir → Unir cámaras.

**En Revisar no aparece nada.** Puede que ya esté todo revisado, o que haya un filtro puesto en la barra de la izquierda.

**En Análisis no hay registros.** Falta revisar eventos, o activar «Incluir eventos sin revisar».

**La fecha o la hora están mal.** El programa las lee del sello que imprime la cámara en la foto. Si la cámara tenía mal la hora, los registros salen con esa hora. Controlala al instalarla.

**Tengo las fotos en Dropbox.** Si usás el programa de Dropbox en la PC, elegí la carpeta como cualquier otra. La página ☁️ Dropbox es para leerlas por internet, sin tenerlas en la PC, y hay que conectarla cada vez que abrís el programa.

**Quiero guardar una copia de seguridad.** Cerrá el programa y copiá la carpeta que figura en «Datos», en la barra de la izquierda. Ahí están los registros, las revisiones y lo aprendido. Las fotos originales no están ahí: guardalas aparte.

**¿Puedo borrar las fotos originales?** Esperá a terminar la revisión y a copiar las que quieras conservar desde 💾 Exportar. Los registros quedan igual, pero ya no vas a poder abrir la foto original ni ver los videos que no hayas abierto antes.

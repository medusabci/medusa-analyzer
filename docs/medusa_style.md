# MEDUSA Style en Analyzer

Analyzer usa el paquete instalable `medusa-style` directamente. MEDUSA Kernel también
depende de él. El código compartido vive en el repositorio `medusa-style` y los ajustes
del producto en [main.qss](../medusa_analyzer/frontend/styles/main.qss).

## Instalación en desarrollo

La integración requiere `medusa-style>=0.5.0.dev0`. Esta versión de desarrollo
incluye los chips, los avisos y el argumento `extra_qss`. Mientras se publica,
instala primero la copia local actualizada o su wheel. Ejecuta los comandos
desde la raíz de Analyzer, con un entorno de Python 3.13 en `.venv`.
Puedes crearlo con `py -3.13 -m venv .venv` si aún no existe.

Para trabajar con ambos repositorios en carpetas hermanas, usa la instalación editable.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ..\medusa-style
```

Para instalar una copia independiente, usa el wheel generado localmente.

```powershell
.\.venv\Scripts\python.exe -m pip install .\dist\medusa-style\medusa_style-0.5.0.dev0-py3-none-any.whl
```

Después de cualquiera de las dos opciones, instala las demás dependencias.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Inventario y reparto de estilos

| Componente | MEDUSA Style | Ajustes de Analyzer |
| --- | --- | --- |
| Tipografía y color | Familias, pesos, tamaños base, paletas clara y oscura, colores de estado y de enlace | Jerarquía de títulos del dashboard y de los flujos. El título principal mide 38 px o 30 px en modo compacto. Los títulos de página y módulo miden 27 px. |
| Formularios y navegación | Campos, selectores, casillas, botones de opción, controles numéricos, iconos, barras de desplazamiento y pestañas | Tamaño y selección de pestañas de características y gráficos, lista de archivos y campo de ruta de salida. |
| Botones | Botón estándar y acción principal con `accent=True`. Se añadieron las variantes `secondary` y `ghost`. | Elección de la variante según la acción, dimensiones de exportación y botones de eventos. |
| Chips | Se añadió `chip=True` para `QLabel`, `QPushButton` y `QFrame`, con estados de interacción y un botón para quitar elementos. | Selector Light/Dark, distintivos de las tarjetas, entidades de Converter, elementos asignados o personalizados, grupos y eventos EEG. |
| Avisos | Se añadió `role="notice"` con fondo suave y borde lateral para `info`, `success`, `warning` y `error`. | [SelectionStatus](../medusa_analyzer/frontend/widgets/selection_status.py) presenta en azul la ayuda para elegir registros. Convierte `idle` en `info` y `ready` en `success`. Ajusta el tamaño y oculta los mensajes vacíos. |
| Paneles y tarjetas | Superficies, bordes y paneles con `panel=True`. | Degradados, dimensiones, foco y estados de las tarjetas. El texto «ENTER WORKFLOW» emplea `$link` para distinguirse de la descripción. |
| Tablas | Fondo, selección, cabeceras, bordes y controles de edición. | Espaciado, cuadrícula y cabeceras de asignación, filas reordenables de bandas, tirador y colores de grupos con texto de contraste. |
| Flujos y progreso | Paleta, barra de progreso, paneles y texto de estado. | Indicador de pasos, ventanas de carga y progreso, registro de avisos y errores, tutorial y ejemplos. |
| Visualización | Colores de ejes, cuadrícula, fondo y trazos, configuración de Matplotlib. | Vista del filtro y diagrama de segmentación en Qt, distinción de tipos de evento y colores elegidos para los datos. |

## Cambio de tema

Los botones **Light** y **Dark** de la cabecera del dashboard cambian el tema
sin recrear las páginas. [app.py](../medusa_analyzer/frontend/app.py) guarda
la selección en `QSettings` con la clave `appearance/theme`. La primera ejecución
y cualquier preferencia desconocida usan el tema oscuro.

Las vistas previas de figuras de publicación y sus exportaciones usan la paleta
clara de MEDUSA Style en un contexto local de Matplotlib. Así se puede revisar
el resultado de la exportación en ambos temas sin cambiar los colores de los
grupos. La pantalla de inicio y los iconos de marca conservan sus imágenes.

## Ilustraciones de las tarjetas

[ExperimentPreview](../medusa_analyzer/frontend/widgets/experiment_preview.py)
dibuja una ilustración fija por experimento con Qt y los colores del tema
activo. Las señales y las gráficas usan datos sintéticos.

Para añadir una escena, registra en `_SCENES` el `id` del experimento que
aparece en `info.json`. La función recibe el pintor y la paleta, y usa un
área de 240 × 120 unidades. Las tarjetas sin escena registrada conservan el
icono indicado en `info.json`.

## Ancho del contenido

El dashboard y los experimentos comparten un ancho máximo de 1.120 píxeles
lógicos, definido por `MAX_CONTENT_WIDTH` en [frontend](../medusa_analyzer/frontend/__init__.py).
El contenido se centra al maximizar la ventana y se adapta al espacio
disponible al reducirla. Las ventanas de carga y progreso siguen cubriendo
toda la página.

## Ampliar la interfaz

Para un control reutilizable, define su aspecto en `medusa_style/assets/qss/base.qss`
y pruébalo en ambos temas. En Analyzer, asigna la propiedad del componente y
limita los ajustes específicos mediante un nombre de objeto o un rol.

```python
button = QPushButton("Light")
button.setCheckable(True)
button.setProperty("chip", True)
```

El selector de la cabecera permite, por ejemplo, cambiar el tamaño de esos dos
botones conservando el tratamiento común de la selección y del foco.

```css
QFrame#dashboardHero QPushButton[chip="true"] {
    font-size: 13px;
}
```

`ms.qt.style_app(app, extra_qss=...)` aplica la plantilla local después de la base.
Ambas se vuelven a renderizar al llamar a `ms.use_theme(...)`. Usa las variables
de la paleta, como `$link`, `$surface` y `$accent_primary_tint`, para que cada
tema aporte sus propios colores. Los widgets con dibujo personalizado pueden
leer la paleta activa o recibir valores mediante `qproperty-` en la plantilla.

Para comprobar los recursos, el cambio de tema, los avisos y las ilustraciones,
ejecuta las pruebas de integración de Qt.

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m unittest tests.test_stylesheet_assets tests.test_experiment_preview
```

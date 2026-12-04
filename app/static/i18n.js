// Idioma de la interfaz: español (original) o inglés. Se elige con el botón ES / EN de la cabecera y
// se recuerda en este navegador. La interfaz está escrita en español; en inglés se traduce el texto
// visible (también el que se añade después: informes, avisos, la revisión por IA en directo):
//   1) frase exacta del diccionario; 2) traducción ya obtenida antes (memoria del navegador);
//   3) sustitución de frases y palabras conocidas; 4) lo que aún quede en español se pide al
//      programa (/api/i18n: tablas propias y, con la IA conectada, Claude) y se aplica al llegar.
// Volver al español restaura el texto original sin recargar.
(function () {
  'use strict';
  const D = {
    // ---- cabecera, navegación y generales
    // ---- suela paramétrica
    'Suela paramétrica': 'Parametric sole', 'Suela paramétrica · AxonTech': 'Parametric sole · AxonTech',
    '← Simulación bilateral': '← Bilateral simulation', 'Suela paramétrica →': 'Parametric sole →',
    '6 · Suela paramétrica': '6 · Parametric sole', 'Entrar en modo suela paramétrica →': 'Enter parametric sole mode →',
    'Abrir sin simulación (CSV de presiones o pie genérico)': 'Open without simulation (pressure CSV or generic foot)',
    'Talla de calzado habitual (EU)': 'Usual shoe size (EU)', 'Talla habitual (EU)': 'Usual size (EU)',
    '1 · Pie de diseño': '1 · Design foot', '2 · Talla y pies': '2 · Size and feet',
    '3 · Capas que recubren el relleno': '3 · Layers covering the infill', '4 · Lattice': '4 · Lattice',
    '5 · Material y ley de rigidez': '5 · Material and stiffness law', 'Generar suela': 'Generate sole',
    '▶ Generar suela': '▶ Generate sole', 'Valores por defecto': 'Defaults', 'Descargas': 'Downloads',
    'Tracción': 'Outsole', 'Pared': 'Sidewall', 'Anillo de pegado': 'Glue ring', 'Cubierta': 'Top skin',
    'Ver solo el relleno': 'Show infill only', 'Mapa de diseño': 'Design map', 'Pie derecho': 'Right foot',
    'Pie izquierdo': 'Left foot', 'Cubierta superior': 'Top skin', 'Perforada (drenaje)': 'Perforated (drainage)',
    'Abierta': 'Open', 'Cerrada': 'Closed', 'Piso de tracción (mm)': 'Outsole (mm)', 'Pared lateral (mm)': 'Sidewall (mm)',
    'Pie genérico (sin escaneo)': 'Generic foot (no scan)', 'CSV de presiones cargado': 'Loaded pressure CSV',
    'Limpieza + presión (sesión)': 'Cleaning + pressure (session)', 'Genere la suela para verla aquí.': 'Generate the sole to see it here.',
    'Genere primero la suela.': 'Generate the sole first.', '⬇ STL imprimible': '⬇ Printable STL',
    'Procesador de mallas plantares': 'Plantar mesh processor', 'Simulación bilateral': 'Bilateral simulation',
    'Simulación bilateral · AxonTech': 'Bilateral simulation · AxonTech', '← Limpieza de un pie': '← Single-foot cleaning',
    'Modo bilateral (dos pies) →': 'Bilateral mode (two feet) →', 'Cargar STL…': 'Load STL…',
    'Ejemplo sintético…': 'Synthetic example…', 'Cargar un escaneo sintético de prueba': 'Load a synthetic test scan',
    'Dos pies: limpieza de ambos escaneos y simulación de bipedestación': 'Two feet: clean both scans and simulate standing',
    'Cargue un STL para empezar': 'Load an STL to start', 'Cargue los escaneos de los dos pies': 'Load the scans of both feet',
    'IA sin conectar · pulse aquí': 'AI not connected · click here', 'IA conectada': 'AI connected',
    'IA desactivada (pruebas)': 'AI disabled (testing)', 'Sin conexión con la IA': 'No connection to the AI',
    'Limpio': 'Clean', 'Con fragmentos': 'With fragments', 'Geometría conectada': 'Connected geometry',
    'Capas superpuestas': 'Overlapping layers', 'Ruido': 'Noise', 'Agujeros': 'Holes', 'Incompleto': 'Incomplete',
    'Todos los defectos': 'All defects', 'Informe': 'Report', 'Exportación': 'Export', 'Parámetros': 'Parameters',
    'Operaciones': 'Operations', 'Sin resultados todavía.': 'No results yet.', 'Sin datos todavía.': 'No data yet.',
    'Aquí aparecerán el análisis, los avisos y la validación.': 'Analysis, warnings and validation will appear here.',
    // ---- conexión con Claude
    'Conectar con Claude (IA)': 'Connect to Claude (AI)', 'Clave de la API': 'API key', 'Modelo': 'Model',
    'Claude Sonnet 5.5 (recomendado)': 'Claude Sonnet 5.5 (recommended)', 'Conectar': 'Connect',
    'Claude Opus 5.5 (más capaz, más caro)': 'Claude Opus 5.5 (most capable, more expensive)', 'Claude Haiku 5.5 (más barato)': 'Claude Haiku 5.5 (cheapest)',
    'Continuar sin IA (solo pruebas)': 'Continue without AI (testing only)',
    'Guardar en este ordenador (archivo .env, no se sube a GitHub)': 'Save on this computer (.env file, never pushed to GitHub)',
    'La IA revisa y reajusta el corte de cada pie y el mapa de presión dentro del proceso. Pegue la clave de la API (Claude Console → API keys; empieza por':
      'The AI reviews and re-tunes the cut of each foot and the pressure map within the process. Paste the API key (Claude Console → API keys; it starts with',
    'Comprobando la conexión…': 'Checking the connection…', 'Conectando con Claude…': 'Connecting to Claude…',
    'Comprobando la clave guardada': 'Checking the saved key', 'Hay una clave guardada': 'There is a saved key',
    'guardada en este ordenador': 'saved on this computer', 'Conectada con': 'Connected with',
    '✓ Conectada con la clave': '✓ Connected with the key', 'No se ha podido conectar.': 'Could not connect.',
    'No hay ninguna clave guardada. Pegue la clave de la API para continuar.': 'No key is saved. Paste the API key to continue.',
    'Pegue la clave de la API (empieza por sk-ant-).': 'Paste the API key (it starts with sk-ant-).',
    '. Pulse «Conectar» para seguir con ella, o pegue otra clave.': '. Click “Connect” to keep using it, or paste another key.',
    'pero no conecta. Pegue una clave válida, o pulse «Conectar» para reintentar.': 'but it does not connect. Paste a valid key, or click “Connect” to retry.',
    'La comprobación ha tardado demasiado. Revise la conexión a Internet.': 'The check took too long. Check the Internet connection.',
    'dejar vacío para usar': 'leave empty to use', 'Sin conexión': 'Offline',
    'No se puede hablar con el programa. ¿Sigue abierta la Terminal con ./run.sh?': 'Cannot reach the program. Is the Terminal with ./run.sh still open?',
    'Respuesta inesperada del programa': 'Unexpected response from the program', 'Respuesta no válida': 'Invalid response',
    // ---- modo bilateral: pasos
    'Escaneos': 'Scans', 'STL pie izquierdo…': 'Left foot STL…', 'STL pie derecho…': 'Right foot STL…',
    'Ejemplo sintético (pareja)': 'Synthetic example (pair)', 'Intercambiar pies': 'Swap feet',
    'Si los archivos están cruzados': 'If the files are crossed', 'Limpieza de cada pie': 'Cleaning of each foot',
    'Procesar ambos escaneos': 'Process both scans',
    'Mismo procesamiento que la aplicación de un pie (segmentación, contorno, suavizado, sólido y validación), por separado para cada pie.':
      'Same processing as the single-foot app (segmentation, contour, smoothing, solid and validation), separately for each foot.',
    'Persona': 'Person', 'Peso corporal': 'Body weight', 'Estatura (opcional)': 'Height (optional)',
    'Modo de equilibrio': 'Balance mode', 'Reparto I/D indicado': 'Given L/R split', 'Centro de masas conocido': 'Known centre of mass',
    'Izquierdo': 'Left', 'Derecho': 'Right', 'Izq.': 'L', 'Der.': 'R', 'Dif.': 'Diff.', 'Asim. %': 'Asym. %',
    'El 50/50 es una hipótesis inicial, no una medición: el reparto real no se puede deducir solo de la forma de los pies.':
      '50/50 is an initial assumption, not a measurement: the real split cannot be deduced from foot shape alone.',
    'Centro de masas, lateral': 'Centre of mass, lateral', 'Centro de masas, anteroposterior': 'Centre of mass, anteroposterior',
    'mm (+ der.)': 'mm (+ right)', '% pie': '% foot',
    'Proyección horizontal del centro de masas (p. ej. de una plataforma de fuerzas o una foto con plomada). El reparto I/D resulta del equilibrio de momentos.':
      'Horizontal projection of the centre of mass (e.g. from a force plate or a plumb-line photo). The L/R split follows from moment equilibrium.',
    'Postura': 'Stance', 'Separación entre talones': 'Heel separation', 'Apertura pie izquierdo': 'Left foot toe-out',
    'Apertura pie derecho': 'Right foot toe-out', 'Avance del pie derecho': 'Right foot advance',
    'Línea de carga de cada pie': 'Load line of each foot', '% desde talón': '% from heel', 'auto': 'auto',
    'Separación «auto»: 17 cm entre centros de talón, la media preferida en bipedestación (McIlroy y Maki, 1997), o, si se indica la estatura, la estimada a partir de ella (≈ 3,3 mm más por cada cm de estatura por encima de 169 cm). 14° entre los ejes de los pies. La línea de carga es donde cae el centro de presiones de cada pie, justo por delante del tobillo.':
      '“Auto” separation: 17 cm between heel centres, the preferred mean in quiet standing (McIlroy & Maki, 1997), or, if height is given, the estimate from it (≈ 3.3 mm more per cm of height above 169 cm). 14° between the foot axes. The load line is where each foot’s centre of pressure falls, just in front of the ankle.',
    'Colocar pies y ver en 3D': 'Place feet and view in 3D', 'Tejido plantar (avanzado)': 'Plantar tissue (advanced)',
    'Escaneo tomado en carga': 'Scan taken under load', 'Descenso del arco interno': 'Medial arch drop',
    'Momento flexor de los dedos': 'Toe flexor moment', 'Giro máximo de los dedos para apoyar': 'Maximum toe rotation to touch down',
    'Factor de no linealidad β': 'Non-linearity factor β', 'Reparto lateral del tejido': 'Lateral tissue spread',
    'Definición de los dedos': 'Toe definition', 'Elevación de la falange proximal': 'Proximal phalanx lift',
    'Reparto lateral en los dedos': 'Lateral spread in the toes', 'Umbral de contacto': 'Contact threshold',
    'Rigidez relativa izq.': 'Relative stiffness L', 'Rigidez relativa der.': 'Relative stiffness R',
    'Relieve redondeado de cada dedo que el escaneo no muestra: pulpejos separados como en la huella real':
      'Rounded relief of each toe that the scan does not show: separate pads as in a real footprint',
    'La falange proximal queda algo levantada: el dedo apoya con el pulpejo': 'The proximal phalanx stays slightly raised: the toe rests on its pad',
    'Por región y por pie: espesor del tejido sin carga t (mm), módulo inicial E₀ (kPa) y no linealidad β. Presión = E₀/β · (e':
      'Per region and per foot: unloaded tissue thickness t (mm), initial modulus E₀ (kPa) and non-linearity β. Pressure = E₀/β · (e',
    '− 1). El descenso del arco se aplica con medio peso por pie y es proporcional a la carga; «auto» lo ajusta a la longitud del pie (8 mm para 25 cm, 0,35 mm por cm; del pie relajado sin carga a de pie) y lo centra en el ápice del arco medido en el escaneo. La columna lateral desciende 0,35 veces ese valor y forma la banda lateral que une el talón con el antepié. Si ha medido la caída del navicular, escríbala aquí. Desactívelo si el escaneo se hizo de pie. Cada dedo gira en su articulación MTF hasta apoyar y se aprieta contra el suelo con el momento flexor (flexores y fascia plantar; por pie con medio peso, proporcional a la carga): el hallux recibe el 40 % y los dedos 2.º–5.º el 60 %.':
      '− 1). The arch drop applies with half body weight per foot and is proportional to load; “auto” sets it from foot length (8 mm for 25 cm, 0.35 mm per cm; from relaxed unloaded foot to standing) and centres it at the arch apex measured in the scan. The lateral column drops 0.35 times that value and forms the lateral band joining heel and forefoot. If you measured navicular drop, enter it here. Disable it if the scan was taken standing. Each toe rotates at its MTP joint until it touches down and is pressed onto the ground by the flexor moment (flexors and plantar fascia; per foot with half body weight, proportional to load): the hallux takes 40 % and toes 2–5 take 60 %.',
    'Simular bipedestación bilateral': 'Simulate bilateral standing', 'Revisión por IA (Claude)': 'AI review (Claude)',
    'Rondas máximas': 'Maximum rounds', 'Rondas máx.': 'Max. rounds', 'Sin IA (solo pruebas)': 'No AI (testing only)',
    'Cambiar clave o modelo': 'Change key or model', 'La IA forma parte del proceso: al': 'The AI is part of the process: when you',
    'procesar': 'process', 'simular': 'simulate',
    ', revisa el corte de cada pie y reajusta los parámetros hasta darlo por bueno; al': ', it reviews the cut of each foot and re-tunes the parameters until it is right; when you',
    ', revisa el mapa de presión y reajusta el modelo. La geometría y la física las calcula siempre el programa.': ', it reviews the pressure map and re-tunes the model. Geometry and physics are always computed by the program.',
    'Repetir la revisión del corte': 'Repeat the cut review', 'Repetir la revisión de la presión': 'Repeat the pressure review',
    'Mapa de presión': 'Pressure map', 'Vista 3D': '3D view', 'Bilateral': 'Bilateral', 'Superior': 'Top', 'Inferior': 'Bottom',
    'Frontal': 'Front', 'Lateral': 'Side', 'Lateral 2': 'Side 2', 'Perspectiva': 'Perspective', 'Trasera': 'Back', 'Encajar': 'Fit',
    'El mapa bilateral aparecerá aquí tras la simulación.': 'The bilateral map will appear here after the simulation.',
    // ---- exportación (bilateral)
    'Paquete alineado (ZIP)': 'Aligned package (ZIP)',
    'STL limpios, mapas PNG, CSV y JSON en los mismos ejes y en milímetros, con un README de marcos. Es lo que hay que subir a la base de datos o enviar a diseño.':
      'Clean STLs, PNG maps, CSV and JSON on the same axes and in millimetres, with a frames README. This is what to upload to the database or send to design.',
    'STL limpio de cada pie': 'Clean STL of each foot', 'Marco': 'Frame', 'Sistema de coordenadas de los STL limpios': 'Coordinate system of the clean STLs',
    'Pie (= x_local_mm, y_local_mm del CSV)': 'Foot (= CSV x_local_mm, y_local_mm)', 'Postura (= x_mm, y_mm del CSV y PNG)': 'Stance (= CSV x_mm, y_mm and PNG)',
    'Escáner original (solo trazabilidad)': 'Original scanner (traceability only)', 'Ambos pies en postura (un STL)': 'Both feet in stance (one STL)',
    'Mapas de presión': 'Pressure maps', 'Mapa bilateral (PNG)': 'Bilateral map (PNG)', 'Izquierdo (PNG)': 'Left (PNG)', 'Derecho (PNG)': 'Right (PNG)',
    'Presiones (CSV)': 'Pressures (CSV)', 'Resultados (JSON)': 'Results (JSON)', 'Marcos y matrices (JSON)': 'Frames and matrices (JSON)',
    'Pie en carga (marco de postura)': 'Loaded foot (stance frame)', 'Ambos': 'Both', 'Ejes comunes:': 'Common axes:',
    'milímetros, vista superior, +X a la derecha de la persona, +Y del talón a los dedos, +Z hacia arriba; el suelo es Z = 0.':
      'millimetres, top view, +X to the person’s right, +Y heel to toes, +Z up; the ground is Z = 0.',
    'Pie:': 'Foot:', 'origen en el centro del talón.': 'origin at the heel centre.', 'Postura:': 'Stance:',
    'origen entre los dos talones. Los archivos se exportan en inglés.': 'origin between both heels. Files are exported in English.',
    // ---- aplicación de un pie
    'Procesamiento automático completo': 'Full automatic processing', '1. Analizar STL': '1. Analyse STL',
    '2. Segmentar superficie plantar': '2. Segment plantar surface', '3. Eliminar geometría no deseada': '3. Remove unwanted geometry',
    '4. Recortar y generar contorno': '4. Trim and build contour', '5. Suavizar': '5. Smooth', '6. Crear sólido cerrado': '6. Build closed solid',
    '7. Validar malla': '7. Validate mesh', '8. Exportar': '8. Export', 'La IA forma parte del': 'The AI is part of the',
    'procesamiento automático': 'automatic processing',
    ': mira el corte (talón, arco, dedos, paredes), reajusta los parámetros y vuelve a cortar hasta darlo por bueno. Solo elige parámetros dentro de límites; la geometría la calcula siempre el programa.':
      ': it looks at the cut (heel, arch, toes, walls), re-tunes the parameters and cuts again until it is right. It only chooses parameters within limits; geometry is always computed by the program.',
    'Ver las vistas que analiza la IA': 'See the views the AI analyses', 'Corrección manual de la segmentación': 'Manual segmentation correction',
    'Navegar': 'Navigate', 'Pincel conservar': 'Keep brush', 'Pincel eliminar': 'Remove brush', 'Grupo conservar': 'Keep group',
    'Grupo eliminar': 'Remove group', 'Elegir planta': 'Pick sole', 'Radio del pincel': 'Brush radius',
    '↶ Deshacer': '↶ Undo', '↷ Rehacer': '↷ Redo', 'Borrar correcciones': 'Clear corrections',
    'Invertir lado plantar': 'Flip plantar side', 'Planta = vista actual': 'Sole = current view',
    'Con un pincel activo: botón izquierdo pinta, botón derecho gira, Mayús+derecho desplaza.': 'With a brush active: left button paints, right button rotates, Shift+right pans.',
    'Girar: arrastrar · Desplazar: botón derecho o Mayús · Zoom: rueda': 'Rotate: drag · Pan: right button or Shift · Zoom: wheel',
    'Pincel: marcar caras que se deben conservar': 'Brush: mark faces to keep', 'Pincel: marcar caras que se deben eliminar': 'Brush: mark faces to remove',
    'Clic: conservar todo el grupo conexo de caras con la misma etiqueta': 'Click: keep the whole connected group of faces with the same label',
    'Clic: eliminar todo el grupo conexo de caras con la misma etiqueta': 'Click: remove the whole connected group of faces with the same label',
    'Clic sobre la planta: se usa como región principal y se vuelve a segmentar': 'Click on the sole: it is used as the main region and segmentation is redone',
    'La cara plantar detectada es la opuesta': 'The detected plantar side is the opposite one',
    'Oriente la vista mirando de frente a la planta y pulse': 'Orient the view looking straight at the sole and click',
    'Plano de corte': 'Cutting plane', 'Activar plano (vista previa en vivo)': 'Enable plane (live preview)', 'Perpendicular a': 'Perpendicular to',
    'eje largo': 'long axis', 'eje ancho': 'width axis', 'eje plantar': 'plantar axis', 'Invertir lado': 'Flip side',
    'Posición': 'Position', 'Inclinación A': 'Tilt A', 'Inclinación B': 'Tilt B', 'Confirmar corte': 'Confirm cut', 'Cancelar': 'Cancel',
    'Quitar cortes (': 'Remove cuts (', 'Restablecer valores': 'Reset values', 'Etapa': 'Stage', 'Sólido final': 'Final solid',
    'Suavizado': 'Smoothed', 'Recortado': 'Trimmed', 'Segmentado': 'Segmented', 'Original limpio': 'Clean original', 'Formato': 'Format',
    'Orientación': 'Orientation', 'la del escaneo': 'as scanned', 'base apoyada en Z=0': 'base resting on Z=0', 'Descargar': 'Download',
    'Archivo original intacto': 'Untouched original file', 'Mirando a la planta': 'Looking at the sole', 'Malla': 'Mesh',
    'Bordes abiertos': 'Open edges', 'Normales': 'Normals', 'Segmentación': 'Segmentation', 'Mapa de desviación': 'Deviation map',
    'Suelte aquí el archivo STL': 'Drop the STL file here', 'Etapas (comparación)': 'Stages (comparison)',
    'Opacidad de superposición': 'Overlay opacity', 'Marque varias etapas para superponerlas. «Volver» descarta las etapas posteriores.':
      'Tick several stages to overlay them. “Back” discards later stages.', 'Volver': 'Back',
    'Original (limpio)': 'Original (clean)', 'Recortado / contorno': 'Trimmed / contour',
    // ---- revisión por IA en directo
    'Revisión por IA en directo': 'Live AI review', 'Fidelidad dedos': 'Toe fidelity', 'Paredes': 'Walls', 'Contorno': 'Contour',
    'Superficie': 'Surface', 'Limpieza': 'Cleanliness', 'Reparto': 'Split', 'Picos': 'Peaks', 'Simetría': 'Symmetry', 'Arco': 'Arch',
    'Dedos: resultado (relieve) y contorno del escaneo': 'Toes: result (relief) and scan outline', 'Detener y quedarme con el mejor': 'Stop and keep the best',
    'Deteniendo… se conserva el mejor resultado': 'Stopping… the best result is kept', 'Lo que está viendo la IA': 'What the AI is looking at',
    'Esperando a la IA…': 'Waiting for the AI…', 'La IA está mirando la ronda': 'The AI is looking at round',
    'Nota': 'Grade', 'nota IA': 'AI grade', 'Se recupera la ronda': 'Restoring round', 'con nota': 'with grade',
    'cambio deshecho: empeoraba la cobertura': 'change undone: it reduced coverage', 'Cambios': 'Changes', 'sin cambios': 'no changes',
    'dado por bueno': 'approved', 'revisión terminada': 'review finished', 'Corte': 'Cut', 'Presión': 'Pressure',
    'limpieza del escaneo': 'scan cleaning', 'corte automático por reglas': 'rule-based automatic cut',
    'suavizado, sólido y validación': 'smoothing, solid and validation', 'simulación bilateral': 'bilateral simulation',
    'nueva simulación con los cambios': 'new simulation with the changes', 'procesamiento automático (sin IA)': 'automatic processing (no AI)',
    'izquierdo': 'left', 'derecho': 'right', 'Detenido': 'Stopped',
    // ---- intercambio de pies
    '¿Ha cargado un pie en el campo del otro? «Intercambiar pies» los cambia en cualquier momento sin reprocesar: se conservan la limpieza, la revisión por IA y, si ya había simulación, se rehace al momento.':
      'Loaded a foot in the other foot’s slot? “Swap feet” switches them at any time without reprocessing: the cleaning and AI review are kept and, if there was a simulation, it is redone at once.',
    'Se sigue en directo: en cada ronda se ve lo que mira la IA y la nota que le pone (0–10). Si se agotan las rondas o la detiene, se queda con la ronda de mejor nota.':
      'You can follow it live: each round shows what the AI is looking at and the grade it gives (0–10). If the rounds run out or you stop it, the best-graded round is kept.',
    'Limpieza y revisión del corte': 'Cleaning and cut review', 'Revisión del corte': 'Cut review', 'Revisión del mapa de presión': 'Pressure map review',
    'Procesamiento con revisión por IA': 'Processing with AI review', 'Pie izquierdo': 'Left foot', 'Pie derecho': 'Right foot',
    'Mapa de presión ': 'Pressure map ', 'nota final': 'final grade', 'se recupera la ronda': 'restored round', 'nota IA': 'AI grade',
    'Procesando los dos escaneos; la IA revisa y reajusta el corte de cada pie': 'Processing both scans; the AI reviews and re-tunes the cut of each foot',
    'Simulando; la IA revisa y reajusta el mapa de presión': 'Simulating; the AI reviews and re-tunes the pressure map',
    'La IA está revisando el corte de los dos pies': 'The AI is reviewing the cut of both feet', 'La IA está revisando el mapa de presión': 'The AI is reviewing the pressure map',
    ': el del campo izquierdo tiene forma de pie derecho y el del derecho, de pie izquierdo.': ': the scan in the left slot is shaped like a right foot and the one in the right slot like a left foot.',
    'Los escaneos parecen cruzados': 'The scans seem crossed', 'Intercambiar ahora (sin reprocesar)': 'Swap now (no reprocessing)',
    'Pies intercambiados sin reprocesar': 'Feet swapped without reprocessing', 'simulación rehecha': 'simulation redone',
    'colocación rehecha': 'placement redone', 'Intercambiando': 'Swapping', 'Pies intercambiados': 'Feet swapped',
    'Intercambia los escaneos izquierdo y derecho conservando la limpieza ya hecha': 'Swaps the left and right scans keeping the cleaning already done',
    // ---- estados y mensajes frecuentes
    'Procesando los dos escaneos': 'Processing both scans', 'Dos sólidos válidos e independientes': 'Two valid, independent solids',
    'Algún sólido no es válido: revíselo antes de simular': 'Some solid is not valid: check it before simulating',
    'Colocando los pies': 'Placing the feet', 'Pies colocados en el suelo común': 'Feet placed on the common ground',
    'Pies colocados, con avisos (ver informe)': 'Feet placed, with warnings (see report)',
    'Simulando la bipedestación bilateral': 'Simulating bilateral standing', 'Generando pareja sintética': 'Generating synthetic pair',
    'Pareja sintética cargada (el derecho tiene el arco más alto)': 'Synthetic pair loaded (the right foot has a higher arch)',
    'Corte revisado por IA: dos sólidos válidos': 'Cut reviewed by AI: two valid solids',
    'Corte revisado, pero algún sólido no es válido': 'Cut reviewed, but some solid is not valid',
    'Análisis completado': 'Analysis completed', 'Analizando': 'Analysing', 'Segmentando la planta': 'Segmenting the sole',
    'Eliminando geometría no deseada': 'Removing unwanted geometry', 'Recortando y generando el contorno': 'Trimming and building the contour',
    'Suavizando': 'Smoothing', 'Creando el sólido': 'Building the solid', 'Validando': 'Validating', 'Exportando': 'Exporting',
    'Procesamiento automático': 'Automatic processing', 'Sólido válido y listo para exportar': 'Valid solid, ready to export',
    'Sólido VÁLIDO: estanco, variedad y sin autointersecciones': 'VALID solid: watertight, manifold and self-intersection free',
    'VÁLIDO: supera todas las comprobaciones': 'VALID: passes all checks', 'NO VÁLIDO: no lo use para fabricar': 'NOT VALID: do not use it for manufacturing',
    'sólido válido': 'valid solid', 'NO válido': 'NOT valid', 'sólido NO válido': 'solid NOT valid', 'Generando ejemplo': 'Generating example',
    'Invirtiendo el lado plantar': 'Flipping the plantar side', 'Fijando la dirección plantar': 'Setting the plantar direction',
    'Lado plantar invertido: vuelva a segmentar': 'Plantar side flipped: segment again',
    'Dirección plantar fijada a la vista actual: vuelva a segmentar': 'Plantar direction set to the current view: segment again',
    'Segmente primero la superficie plantar (operación 2)': 'Segment the plantar surface first (operation 2)',
    'El mapa de desviación requiere ejecutar el suavizado': 'The deviation map requires running the smoothing',
    'Descartar las etapas posteriores y continuar desde aquí': 'Discard later stages and continue from here',
    'No se pudo exportar': 'Export failed', 'Archivo exportado': 'File exported', 'STL cargado': 'STL loaded',
    // ---- informes (etiquetas)
    'A · Conjunto bilateral': 'A · Bilateral overview', 'Fuerza gravitatoria (m·g)': 'Gravitational force (m·g)',
    'Fuerza soportada por los pies': 'Force supported by the feet', 'Fuerza soportada': 'Supported force',
    'Reparto izquierdo / derecho': 'Left / right split', 'Origen del reparto': 'Split source', 'Presión máxima global': 'Global peak pressure',
    'Presión media global': 'Global mean pressure', 'Superficie de contacto total': 'Total contact area', 'Superficie de contacto': 'Contact area',
    'Centro de presiones global (x, y)': 'Global centre of pressure (x, y)', 'Centro de presiones (x, y)': 'Centre of pressure (x, y)',
    'Centro de masas indicado (x, y)': 'Given centre of mass (x, y)', 'Error de equilibrio de fuerzas': 'Force equilibrium error',
    'Error de equilibrio de momentos': 'Moment equilibrium error', 'Disposición bilateral': 'Bilateral layout',
    'Ángulo entre los ejes de los pies': 'Angle between the foot axes',
    'Coordenadas: origen en el punto medio entre los centros de los talones, X hacia la derecha, Y hacia delante.':
      'Coordinates: origin at the midpoint between heel centres, X to the right, Y forward.',
    'Comparación izquierdo / derecho': 'Left / right comparison', 'Indicador': 'Indicator',
    'Asimetría = 2·|I − D| / (I + D) · 100. Se resaltan las superiores al 10 %.': 'Asymmetry = 2·|L − R| / (L + R) · 100. Values above 10 % are highlighted.',
    'Porcentaje del peso': 'Share of body weight', 'Presión máxima': 'Peak pressure', 'Presión media': 'Mean pressure',
    'Talón / mediopié / antepié / dedos': 'Heel / midfoot / forefoot / toes', 'Índice del arco (Cavanagh)': 'Arch index (Cavanagh)',
    'Tipo de huella simulada': 'Simulated footprint type', 'Talón unido al antepié (banda lateral)': 'Heel joined to forefoot (lateral band)',
    'no (huella cortada en el mediopié)': 'no (footprint broken at the midfoot)', 'sí · banda de': 'yes · band of', 'sí': 'yes', 'no': 'no',
    'mm en su punto más estrecho': 'mm at its narrowest', 'Dedos que apoyan': 'Toes touching', 'Dedos: giro medio de asentamiento': 'Toes: mean settling rotation',
    'CoP desde el talón': 'CoP from heel', '% de la longitud desde el borde posterior': '% of length from the rear edge',
    '% desde el centro del talón': '% from the heel centre', 'Arco interno sin carga (escaneo)': 'Unloaded medial arch (scan)',
    '% de la longitud) · ápice al': '% of length) · apex at', 'Descenso del arco interno aplicado': 'Medial arch drop applied',
    'Descenso de la columna lateral': 'Lateral column drop', 'Giro del pie para el equilibrio': 'Foot rotation for equilibrium',
    'Compresión máx. del tejido': 'Max. tissue compression', 'Apoyo inicial (asentamiento por gravedad)': 'Initial contact (gravity settling)',
    'Región': 'Region', 'Dedo': 'Toe', '% peso': '% weight', 'máx. kPa': 'peak kPa', 'giro': 'rotation', 'sin apoyo': 'no contact',
    'Giro: el que necesita cada dedo en su articulación MTF, desde la postura del escaneo, para apoyar en el suelo.':
      'Rotation: what each toe needs at its MTP joint, from the scanned posture, to touch the ground.',
    'Pie en carga': 'Loaded foot', 'sin carga': 'unloaded', 'en carga': 'loaded', 'cambio': 'change', 'Longitud': 'Length',
    'Anchura del antepié': 'Forefoot width', 'Anchura del talón': 'Heel width', 'Descenso del arco': 'Arch drop',
    'Profundidad del arco (antes → después)': 'Arch depth (before → after)', 'Profundidad del arco': 'Arch depth',
    'El escaneo ya estaba en carga: no se añade expansión.': 'The scan was already under load: no expansion is added.',
    'STL del pie en carga en «Exportación».': 'loaded-foot STL in “Export”.',
    'Talón medial': 'Medial heel', 'Talón lateral': 'Lateral heel', 'Mediopié': 'Midfoot', 'Antepié 1.er MTT': 'Forefoot MT 1',
    'Antepié 2.º–3.er': 'Forefoot MT 2–3', 'Antepié 4.º–5.º': 'Forefoot MT 4–5', 'Hallux': 'Hallux', 'Dedos 2.º–5.º': 'Toes 2–5',
    'Revisión por IA': 'AI review', 'Corte pie': 'Cut, foot', 'corte dado por bueno': 'cut approved', 'última ronda:': 'last round:',
    'deshecho: empeoraba la cobertura': 'undone: it reduced coverage', 'Falla': 'Fails', 'aviso(s)': 'warning(s)', 'ronda(s)': 'round(s)',
    'Análisis del STL': 'STL analysis', 'Análisis': 'Analysis', 'Archivo': 'File', 'Nombre': 'Name', 'Triángulos': 'Triangles',
    'Dimensiones': 'Dimensions', 'Unidades del archivo': 'File units', 'Componentes': 'Components', 'Caras degeneradas': 'Degenerate faces',
    'Caras / vértices duplicados': 'Duplicate faces / vertices', 'Aristas / vértices no variedad': 'Non-manifold edges / vertices',
    'Aristas con normales incoherentes': 'Edges with inconsistent normals', 'Bordes abiertos (aristas)': 'Open edges (edges)',
    'Agujero máximo': 'Largest hole', 'Capas superpuestas (proyección)': 'Overlapping layers (projection)',
    'Pares de triángulos que se intersecan': 'Intersecting triangle pairs', 'Variación de densidad (P95/P5)': 'Density variation (P95/P5)',
    'Orientación plantar': 'Plantar orientation', 'Segmentación y corte de plantilla': 'Segmentation and insole cut', 'Tipo de corte': 'Cut type',
    'Caras conservadas': 'Faces kept', 'Regiones dudosas': 'Doubtful regions', 'Eliminado (caras / área)': 'Removed (faces / area)',
    'Geometría eliminada (caras / área)': 'Removed geometry (faces / area)', 'Recorte y contorno': 'Trimming and contour',
    'Contorno y remallado': 'Contour and remeshing', 'Resolución': 'Resolution', 'Vértices interpolados (agujeros)': 'Interpolated vertices (holes)',
    'Área interpolada': 'Interpolated area', 'Planos de corte': 'Cutting planes', 'Plantilla: cobertura': 'Insole: coverage', 'Puntuación': 'Score',
    'Reajustes automáticos': 'Automatic re-tunes', 'Suavizado adaptativo': 'Adaptive smoothing', 'Método': 'Method',
    'Textura medida en este escaneo': 'Texture measured in this scan', 'Intervención media': 'Mean intervention',
    'Desplazamiento medio / máx.': 'Mean / max. displacement', 'Planta preservada (±': 'Sole preserved (±',
    'Zona con relieve conservado': 'Area with relief kept', 'Zona cóncava protegida': 'Protected concave area',
    'Grano fino eliminado (<': 'Fine grain removed (<', 'Sólido': 'Solid', 'Sólido cerrado': 'Closed solid', 'Espesor': 'Thickness',
    'Espesor mín. / máx.': 'Min. / max. thickness', 'Volumen': 'Volume', 'Material': 'Material', 'Base': 'Base',
    'Validación del sólido': 'Solid validation', 'Control de calidad': 'Quality control', 'Desviación RMS / P95 / máx.': 'RMS / P95 / max. deviation',
    'Desviación respecto al escaneo (media)': 'Deviation from the scan (mean)', 'Cambio relativo de curvatura': 'Relative curvature change',
    'Ángulo mínimo de triángulo': 'Minimum triangle angle', 'Vértices / caras': 'Vertices / faces', 'Caras / vértices': 'Faces / vertices',
    'Resolución de la malla': 'Mesh resolution', 'Huella': 'Footprint', 'Pared': 'Wall', 'Pared lateral': 'Lateral wall',
    'Copa del talón': 'Heel cup', 'Pestaña medial (arco)': 'Medial flange (arch)', 'Borde del antepié': 'Forefoot rim', 'Borde de los dedos': 'Toe rim',
    'Planta aislada': 'Isolated sole', 'Agujeros rellenados': 'Holes filled', 'Contorno limpio': 'Clean contour', 'no calculado': 'not computed',
    'Análisis por tamaño de detalle: nivel típico medido y parte de la superficie donde se conserva por ser relieve real.':
      'Analysis by detail size: typical measured level and share of the surface kept as real relief.',
    // ---- parámetros (nombres y ayudas)
    'Ángulo máximo': 'Maximum angle', 'Ángulo de semilla': 'Seed angle', 'Ángulo de pliegue': 'Crease angle', 'Separación de capas': 'Layer separation',
    'Distancia de islas': 'Island distance', 'Salto de altura de islas': 'Island height jump', 'Puente de huecos': 'Gap bridging',
    'Área mínima de isla': 'Minimum island area', 'Radio de normales': 'Normal radius', 'Pendiente máx. de pared': 'Max. wall slope',
    'Holgura del borde lateral del mediopié': 'Lateral midfoot rim clearance', 'Cierre del contorno': 'Contour closing',
    'Apertura del contorno': 'Contour opening', 'Regularización': 'Regularisation', 'Retranqueo': 'Inset', 'Nivel de alisado': 'Smoothing level',
    'Tamaño máx. de irregularidad': 'Max. irregularity size', 'Protección de detalle': 'Detail protection', 'Grano mínimo': 'Minimum grain',
    'Tolerancia de desviación': 'Deviation tolerance', 'Radio (método local)': 'Radius (local method)', 'Iteraciones (método local)': 'Iterations (local method)',
    'Preservación de curvatura (local)': 'Curvature preservation (local)', 'Protección del arco (local)': 'Arch protection (local)',
    'Umbral de ruido (local)': 'Noise floor (local)', 'Espesor mínimo bajo la superficie': 'Minimum thickness below the surface',
    'espesor uniforme': 'uniform thickness', 'multiescala (superficie lisa)': 'multiscale (smooth surface)', 'local (conservador)': 'local (conservative)',
    'plantilla: planta + copa de talón + pestañas': 'insole: sole + heel cup + flanges', 'solo planta (por pendiente)': 'sole only (by slope)',
    'hacia el interior del pie (positivo)': 'into the foot (positive)', 'bajo la planta (plantilla)': 'below the sole (insole)',
    'Pendiente hasta la que crece la planta (más alto = sube más por los laterales)': 'Slope up to which the sole grows (higher = climbs further up the sides)',
    'Pendiente máxima de las caras claramente plantares': 'Maximum slope of clearly plantar faces',
    'Ángulo entre caras vecinas que actúa como barrera': 'Angle between neighbouring faces that acts as a barrier',
    'Distancia a partir de la cual dos superficies son capas distintas': 'Distance from which two surfaces are separate layers',
    'Distancia máxima a la planta para conservar una isla como dudosa': 'Maximum distance to the sole to keep an island as doubtful',
    'Salto máximo de altura entre la isla y la planta': 'Maximum height jump between island and sole',
    'Anchura de huecos entre regiones que se rellenan con caras reales': 'Width of gaps between regions filled with real faces',
    'Las islas menores se descartan': 'Smaller islands are discarded', 'Escala de suavizado de normales (mayor = más robusto al ruido)': 'Normal smoothing scale (larger = more robust to noise)',
    'Altura de la pared del talón sobre el suelo (≤ 10 mm se considera baja)': 'Heel wall height above the ground (≤ 10 mm counts as low)',
    '0 = automática: altura del arco medida + 6 mm': '0 = automatic: measured arch height + 6 mm',
    'Altura de la pared lateral del mediopié sobre el suelo': 'Lateral midfoot wall height above the ground',
    'Altura del borde en el antepié': 'Rim height at the forefoot', 'Altura del borde en los dedos': 'Rim height at the toes',
    'Paredes más verticales no se pueden representar como campo de alturas': 'Steeper walls cannot be represented as a height field',
    'Une grietas y muescas más estrechas que el doble de este radio': 'Joins cracks and notches narrower than twice this radius',
    'Elimina picos y lenguas finas': 'Removes spikes and thin tongues', 'Suaviza el trazado del contorno': 'Smooths the contour path',
    'Desplaza el borde hacia el interior': 'Moves the rim inwards', '0 = rellenar todos los agujeros interiores': '0 = fill all interior holes',
    '0 = automática según la densidad del escaneo': '0 = automatic from scan density',
    '0 = no tocar · 1 = máximo. Se ajusta solo a la textura medida en cada escaneo (con o sin calcetín)': '0 = untouched · 1 = maximum. Adapts itself to the texture measured in each scan (with or without sock)',
    'Las irregularidades de pequeña amplitud hasta este tamaño se eliminan; lo mayor se considera forma del pie': 'Small-amplitude irregularities up to this size are removed; anything larger is treated as foot shape',
    'Más alto = se conserva más relieve localizado (dedos, pliegues); más bajo = más liso': 'Higher = more local relief is kept (toes, creases); lower = smoother',
    'Todo detalle menor que esto se elimina siempre (grano del sensor, puntos aislados)': 'Any detail smaller than this is always removed (sensor grain, stray points)',
    'Límite de cambio respecto a la superficie sin grano. 0 = sin límite': 'Limit of change relative to the grain-free surface. 0 = no limit',
    'Solo método local': 'Local method only', 'Solo método local: escala por debajo de la cual las irregularidades se consideran ruido': 'Local method only: scale below which irregularities count as noise',
    'Solo método local: protege pliegues y relieves marcados': 'Local method only: protects creases and marked relief',
    'Solo método local: protege las zonas cóncavas': 'Local method only: protects concave areas',
    'Solo método local: por debajo de esta rugosidad casi no se interviene': 'Local method only: below this roughness there is hardly any intervention',
  };
  // Palabras y fragmentos para el texto que se compone con cifras (informes, estados).
  const W = {
    'talon': 'heel', 'antepie': 'forefoot', 'contorno': 'contour',
    'limpieza': 'cleanliness', 'mediopie': 'midfoot', 'picos': 'peaks', 'simetria': 'symmetry',
    'cobertura': 'coverage', 'mejor': 'best', 'ronda': 'round', 'listo': 'ready', 'Ronda': 'Round',
    'ajustar': 'adjust', 'correcto': 'approved',
    'Pie': 'Foot', 'pie': 'foot', 'pies': 'feet', 'Pies': 'Feet', 'ronda(s)': 'round(s)', 'rondas': 'rounds', 'nota': 'grade',
    'cobertura': 'coverage', 'Equilibrio': 'Balance', 'máx.': 'max.', 'mín.': 'min.', 'media': 'mean', 'peso': 'weight',
    'Cargando': 'Loading', 'cargado': 'loaded', 'válido': 'valid', 'válidos': 'valid', 'sólido': 'solid', 'sólidos': 'solids',
    'caras': 'faces', 'aviso': 'warning', 'avisos': 'warnings', 'con': 'with', 'sin': 'without', 'y': 'and', 'o': 'or',
    'del': 'of the', 'de': 'of', 'el': 'the', 'la': 'the', 'los': 'the', 'las': 'the', 'en': 'in', 'por': 'by', 'para': 'for',
    'Segmentación': 'Segmentation', 'se elimina el': 'removes', 'del área': 'of the area', 'región(es) dudosa(s) en amarillo; revíselas': 'doubtful region(s) in yellow; check them',
    'Suavizado': 'Smoothing', 'desplazamiento medio': 'mean displacement', 'resolución': 'resolution', 'Sólido creado': 'Solid created',
    'Valídelo antes de exportar': 'Validate it before exporting', 'Resultado NO válido': 'Result NOT valid', 'Sólido NO válido': 'Solid NOT valid',
    'Sólido válido, con avisos': 'Valid solid, with warnings', 'IA': 'AI', 'Ronda': 'Round', 'de la longitud': 'of length',
    'mm · conservado': 'mm · kept', 'mm (pendiente': 'mm (slope', '°, alabeo': '°, roll', 'lado detectado': 'detected side',
    'caras marcadas para': 'faces marked to', 'conservar': 'keep', 'eliminar': 'remove', 'Volviendo a': 'Going back to',
    'desplazamiento del suavizado': 'smoothing displacement', 'Rugosidad local (mediana': 'Local roughness (median',
    'Rugosidad local (P95': 'Local roughness (P95', 'Arista: mediana (P5–P95': 'Edge: median (P5–P95', 'Longitud (posible': 'Length (possible',
    'hecho': 'done', 'Error': 'Error', 'derecho': 'right', 'izquierdo': 'left', 'Talón': 'Heel', 'Antepié': 'Forefoot', 'Dedos': 'Toes',
    'arco': 'arch', 'talón': 'heel', 'dedos': 'toes', 'paredes': 'walls', 'superficie': 'surface', 'corte': 'cut', 'mapa': 'map',
    'presión': 'pressure', 'simulación': 'simulation', 'reparto': 'split', 'contacto': 'contact', 'Superficie': 'Surface',
  };
  const ES = /[áéíóúñ¿¡]|\b(el|la|los|las|del|pie|pies|con|por|sin|que|una?|se|en|y|de)\b/i;
  const LANG_KEY = 'axontech.lang', CACHE_KEY = 'axontech.i18n.cache';
  let cache = {};
  try { cache = JSON.parse(localStorage.getItem(CACHE_KEY) || '{}'); } catch (e) { cache = {}; }
  let lang = 'es';
  try { lang = localStorage.getItem(LANG_KEY) === 'en' ? 'en' : 'es'; } catch (e) { /* navegador sin almacenamiento */ }

  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const phraseList = Object.entries({ ...W, ...D }).filter(([k]) => k.length >= 2).sort((a, b) => b[0].length - a[0].length);
  const phraseRe = phraseList.map(([k, v]) => [new RegExp(`(?<![\\p{L}\\p{N}])${esc(k)}(?![\\p{L}])`, 'gu'), v]);

  function lookup(k) {
    if (D[k] !== undefined) return D[k];
    if (W[k] !== undefined) return W[k];
    if (cache[k] !== undefined) return cache[k];
    return undefined;
  }
  function tr(s) {
    const m = /^(\s*)([\s\S]*?)(\s*)$/.exec(s);
    const pre = m[1], post = m[3], key = m[2].replace(/\s+/g, ' ');
    if (!key || !/\p{L}{2}/u.test(key)) return s;
    let hit = lookup(key);
    if (hit !== undefined) return pre + hit + post;
    const t = /^([\s\S]*?)([\s.:…]+)$/.exec(key);              // «Procesando…», «Pie:», etc.
    if (t && (hit = lookup(t[1])) !== undefined) return pre + hit + t[2] + post;
    if (ES.test(key)) want(key);
    let out = key;
    for (const [re, v] of phraseRe) out = out.replace(re, v);
    // Frases libres largas (diagnósticos de la IA, avisos) que no se traducen enteras con las tablas:
    // se dejan como están hasta que llegue su traducción completa; mezclar idiomas palabra a palabra
    // se lee peor. Lo corto y lo compuesto con cifras se traduce por frases y palabras al momento.
    if (ES.test(out) && key.split(' ').length > 9 && !/\d/.test(key)) return s;
    return pre + out + post;
  }

  // ---- lo que no cubren las tablas: se pide al programa por lotes
  let queue = new Set(), timer = null;
  const pending = new Map();   // texto original -> nodos/atributos que lo usan
  function want(key) { if (key.length < 400) { queue.add(key); if (!timer) timer = setTimeout(flush, 350); } }
  async function flush() {
    timer = null;
    const texts = [...queue].filter((t) => cache[t] === undefined).slice(0, 120);
    queue = new Set();
    if (!texts.length || lang !== 'en') return;
    try {
      const r = await fetch('/api/i18n', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ texts }) });
      const d = await r.json();
      let changed = false;
      for (const [k, v] of Object.entries(d.translations || {})) if (v && v !== k) { cache[k] = v; changed = true; }
      if (changed) {
        try { localStorage.setItem(CACHE_KEY, JSON.stringify(cache)); } catch (e) { /* lleno */ }
        for (const [k, targets] of pending) if (cache[k] !== undefined) { targets.forEach(apply); pending.delete(k); }
      }
    } catch (e) { /* sin servidor: queda la traducción por frases */ }
  }

  // ---- aplicar y restaurar
  const ORIG = new WeakMap();      // nodo de texto -> texto original en español
  const ATTRS = ['title', 'placeholder', 'aria-label', 'alt'];
  let busy = false;
  function apply(target) {
    if (target.nodeType === 3) {
      const node = target, orig = ORIG.has(node) ? ORIG.get(node).src : node.data;
      const out = tr(orig);
      ORIG.set(node, { src: orig, out });
      if (node.data !== out) node.data = out;
      const k = orig.trim().replace(/\s+/g, ' ');
      if (lookup(k) === undefined && ES.test(k)) {
        if (!pending.has(k)) pending.set(k, new Set());
        pending.get(k).add(node);
      }
    } else if (target.el) {
      const { el, a } = target, store = el.__axI18n || (el.__axI18n = {});
      const src = store[a] !== undefined && el.getAttribute(a) === store[a].out ? store[a].src : el.getAttribute(a);
      if (src == null) return;
      const out = tr(src);
      store[a] = { src, out };
      if (el.getAttribute(a) !== out) el.setAttribute(a, out);
    }
  }
  function walk(root) {
    if (!root) return;
    if (root.nodeType === 3) { if (!skip(root.parentNode)) apply(root); return; }
    if (root.nodeType !== 1 || skip(root)) return;
    for (const a of ATTRS) if (root.hasAttribute && root.hasAttribute(a)) apply({ el: root, a });
    const it = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    let n;
    while ((n = it.nextNode())) {
      if (n.nodeType === 1) { if (skip(n)) continue; for (const a of ATTRS) if (n.hasAttribute(a)) apply({ el: n, a }); }
      else if (!skip(n.parentNode)) apply(n);
    }
  }
  function skip(el) {
    for (let e = el; e && e.nodeType === 1; e = e.parentNode) {
      const t = e.tagName;
      if (t === 'SCRIPT' || t === 'STYLE' || t === 'CODE' || t === 'TEXTAREA' || (e.hasAttribute && e.hasAttribute('data-no-i18n'))) return true;
    }
    return false;
  }
  function restore(root) {
    const it = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    let n;
    while ((n = it.nextNode())) {
      if (n.nodeType === 3) { const o = ORIG.get(n); if (o && n.data === o.out) n.data = o.src; ORIG.delete(n); }
      else if (n.__axI18n) { for (const [a, v] of Object.entries(n.__axI18n)) if (n.getAttribute(a) === v.out) n.setAttribute(a, v.src); n.__axI18n = null; }
    }
    if (document.__axTitle) document.title = document.__axTitle;
  }
  const obs = new MutationObserver((muts) => {
    if (lang !== 'en' || busy) return;
    busy = true;
    try {
      for (const m of muts) {
        if (m.type === 'characterData') {
          const o = ORIG.get(m.target);
          if (!o || m.target.data !== o.out) { ORIG.delete(m.target); if (!skip(m.target.parentNode)) apply(m.target); }
        } else if (m.type === 'attributes') {
          if (ATTRS.includes(m.attributeName) && !skip(m.target)) apply({ el: m.target, a: m.attributeName });
        } else m.addedNodes.forEach(walk);
      }
    } finally { busy = false; }
  });

  function translateAll() {
    busy = true;
    try {
      if (!document.__axTitle) document.__axTitle = document.title;
      document.title = tr(document.__axTitle);
      walk(document.body);
    } finally { busy = false; }
  }
  function setLang(l) {
    lang = l === 'en' ? 'en' : 'es';
    try { localStorage.setItem(LANG_KEY, lang); } catch (e) { /* sin almacenamiento */ }
    document.documentElement.lang = lang;
    busy = true;
    try { if (lang === 'en') translateAll(); else restore(document.body); } finally { busy = false; }
    paintToggle();
    window.dispatchEvent(new CustomEvent('ax-langchange', { detail: { lang } }));
  }
  function paintToggle() {
    document.querySelectorAll('.lang-toggle button').forEach((b) => b.classList.toggle('on', b.dataset.lang === lang));
  }
  function mountToggle() {
    const header = document.querySelector('header');
    if (!header || header.querySelector('.lang-toggle')) return;
    const box = document.createElement('div');
    box.className = 'lang-toggle';
    box.setAttribute('data-no-i18n', '');
    box.innerHTML = '<button type="button" data-lang="es" title="Español">ES</button><button type="button" data-lang="en" title="English">EN</button>';
    box.addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) setLang(b.dataset.lang); });
    const status = header.querySelector('#status');
    header.insertBefore(box, status || null);
    paintToggle();
  }

  window.AX_I18N = {
    get lang() { return lang; },
    get locale() { return lang === 'en' ? 'en-GB' : 'es-ES'; },
    t: (s) => (lang === 'en' ? tr(String(s)) : String(s)),
    setLang,
  };
  document.addEventListener('DOMContentLoaded', () => {
    mountToggle();
    document.documentElement.lang = lang;
    obs.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
    if (lang === 'en') translateAll();
  });
})();

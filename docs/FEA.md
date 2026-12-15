# Simulación FEA de la suela

**Pregunta que responde:** ¿cede el lattice lo que tiene que ceder? Se aplica al lattice la carga
del pie y se compara con dos referencias:

- la **ley de diseño** de la suela paramétrica;
- una **suela normal maciza**.

- **Interfaz:** `http://127.0.0.1:8000/fea` (enlazada desde `/suela` y `/bilateral`).
- **Línea de órdenes:** `python cli_sole_fea.py suela.stl [--pie derecho] [--peso 70] [--csv presiones.csv] [--detallada]`.
- **Código:**
  - `core/sole_fea.py`: modelo, carga, resultados;
  - `core/voxel_fea.py`: solver de elementos finitos.

## 1. Modelo y cara de apoyo

- **Qué se puede simular:** cualquier STL de suela (de la herramienta o de otro CAD) o la suela
  generada en la sesión. La suela generada sabe qué celda hay en cada zona; para un STL cualquiera
  se elige la ley de la celda o se usa la media de las cuatro.
- **Unidades:** si el STL parece estar en metros o en centímetros, se pasa a mm y se avisa.
- **Cara de apoyo:**
  - Se buscan las caras planas del casco convexo de la malla.
  - Se elige la que tiene más superficie real pegada (a menos de 0,6 mm y mirando hacia fuera): son
    los tacos del piso de tracción.
  - La suela se gira para dejar esa cara en el suelo (z = 0). Una suela con balancín apoya así en el
    talón y en el antepié.
  - En la vista se marca en verde. Si sale al revés, *Invertir la cara de apoyo*.
- **Orientación:**
  - El eje largo (componentes principales en planta) pasa a Y.
  - El extremo más ancho es el antepié (+Y).
  - X = Y × Z, sin reflejar la pieza.
- **Suela normal:** la suela inyectada de referencia de la herramienta, maciza, escalada a la misma
  longitud y al mismo pie. El material se elige entre:

  | Material | Shore A | ν |
  |---|---|---|
  | EVA inyectada | 55 | 0,30 |
  | Caucho / TPR | 65 | 0,45 |
  | PU | 60 | 0,40 |

  La dureza se puede cambiar. Los módulos salen de la dureza por la relación de Gent, igual que en
  la suela paramétrica: F39 (65 A) da 4,4 MPa y EVA (55 A) da 3,0 MPa.

## 2. Carga

El pie se coloca sobre la cara de apoyo con el mismo criterio que la suela paramétrica: el talón a
4 mm del interior de la copa y la línea media centrada. Puede ser:

- el pie de la sesión (limpieza y mapa de presión);
- el CSV de presiones;
- el pie genérico.

**Casos de carga:**

| Caso | Fuerza | Reparto |
|---|---|---|
| De pie | peso × % sobre este pie | mapa de presión estático |
| Marcha · apoyo de talón | 1,2 × peso | mapa ponderado hacia el retropié |
| Marcha · despegue | 1,2 × peso | mapa ponderado hacia el antepié y los dedos |

**Modos de carga:**

- **Presión del mapa** (por defecto). La presión plantar se aplica tal cual sobre la cara de apoyo.
  Es la prueba directa de rigidez: con esa presión, ¿cuánto cede cada zona?
- **Tejido blando** (reparto, experimental). El pie se modela como en la simulación bilateral:
  - un tejido no lineal por regiones, p = E0/β·(e^(β·δ/t) − 1), entre el hueso, que baja como un
    sólido rígido, y la suela;
  - la indentación sobre el suelo rígido sale del propio mapa;
  - sobre la suela, el hueso baja hasta equilibrar la fuerza del caso;
  - se resuelve con rigidez secante y relajación.

  Este modo da cómo reparte la presión una suela más blanda. Es experimental: supone que el pie ya
  se adapta a la forma de la cara de apoyo, y la flexión de una suela con balancín puede concentrar
  la carga en el talón y el antepié.

**Suelo:**

- Contacto unilateral sin deslizamiento, por penalización y con conjunto activo.
- Al empezar se dan por apoyados los nodos a menos de 1,5 mm del suelo.
- En cada iteración se liberan los que se despegan y se añaden los que llegan al suelo.

## 3. Dos niveles de detalle

**Rápida** (vóxel de 1,2–1,5 mm):

- La suela se voxeliza fina (un tercio del vóxel).
- Las capas macizas se separan del lattice:
  - en cada columna, la capa que empieza en la cara superior (hasta 4 mm) y la que empieza en la
    inferior (hasta 6 mm);
  - y las columnas sin huecos.
- Las capas macizas entran con su fracción de volumen.
- El lattice es un material equivalente:
  - densidad relativa medida en una ventana del tamaño de la celda;
  - E\*/Es = C·ρ̄ⁿ con las constantes calibradas (`assets/sole_lattice_calibration.json`).
- El lattice equivalente tiene ν = 0,1. Su módulo se ajusta para que su módulo en compresión
  confinada sea el de la calibración, que se hizo con caras laterales de simetría.

**Detallada** (vóxel de 0,45–0,6 mm):

- Cada vóxel sólido es un hexaedro con el material de impresión: se simulan las barras reales.
- Parte de la solución rápida, de su contacto con el suelo y de su desplazamiento.
- 0,45 mm es la resolución de la calibración. Con 0,6 mm las barras más finas quedan peor
  resueltas.
- La suela normal usa 1 mm.

**Solver** (`core/voxel_fea.py`):

- Hexaedros de 8 nodos sin ensamblar la matriz fina: todos los vóxeles comparten la matriz
  elemental y solo cambia el módulo.
- Gradiente conjugado con un V-ciclo multimalla geométrico:
  - niveles gruesos por agrupación 2×2×2 con la proyección de Galerkin exacta, elemento a elemento;
  - suavizado de Chebyshev de grado 3;
  - nivel más grueso por Cholesky denso.
- Iteraciones del PCG:
  - un bloque macizo: unas 10;
  - una suela lattice rápida: unas 10–25;
  - la detallada, partiendo de la rápida: unas 15–30.
- Solo se simula la mayor pieza unida por caras. Las uniones por arista o vértice no transmiten
  carga.

## 4. Resultados

**Por suela y caso:**

| Resultado | Qué es |
|---|---|
| Compresión | Pérdida de espesor de cada columna (mm, y % del espesor) |
| Hundimiento | Cuánto baja la cara de apoyo. Incluye la flexión de una puntera con balancín |
| Presión | Pico y media |
| Área de contacto | — |
| Deformación del material | Equivalente de von Mises, percentiles 50/95/99. En la rápida es la del material equivalente |
| Energía de deformación | — |

**Por zona** (talón, mediopié, cabezas metatarsianas, dedos):

- compresión media y máxima;
- rigidez: fuerza de la zona / compresión media, en N/mm;
- presión;
- y, en la suela lattice:
  - **deformación de la capa lattice**: la diferencia de desplazamiento vertical entre su cara
    superior y su cara inferior, dividida por su altura;
  - la **deformación de diseño** que le corresponde.

**Deformación de diseño:** la misma ley que la suela paramétrica.

1. Módulo objetivo E\* = Pd / ε(Pd).
   - Pd = f_carga · P_estática, con los mínimos de soporte del arco y de toda la suela.
   - ε = ε_ref · (Pd/P_ref)^β, limitada.
   - Si la suela es la generada en la sesión, se usan sus parámetros.
2. La deformación esperada con la presión del caso es P_caso / E\*.

**Veredicto:** cociente medida / esperada.

| Cociente | Veredicto |
|---|---|
| < 0,75 | más rígido que el diseño |
| 0,75–1,33 | según el diseño |
| > 1,33 | más blando que el diseño |

**Salidas (en inglés):**

- `sole_fea_report.json`;
- `sole_fea_zones.csv`;
- un PNG por caso. Columnas: compresión, presión y deformación del lattice (o compresión en % en la
  suela normal; presión sobre suelo rígido en el modo con tejido).

## 5. Límites

- **Elasticidad lineal** (pequeñas deformaciones).
  - Por encima de ~25 % de compresión, el hundimiento real es menor: el material y las celdas se
    rigidizan al cerrarse. Se avisa.
  - La flexión grande de una puntera con balancín también es aproximada.
- **Hexaedros de integración completa con ν = 0,45** (material de impresión): son algo rígidos en
  flexión. La calibración de Gibson–Ashby usa los mismos elementos, así que la rápida y la detallada
  son coherentes entre sí. Para un valor absoluto más fiable, use la detallada a 0,45 mm.
- **Sin el corte del zapato:** no se modelan el corte ni la plantilla de limpieza.
- **Marcha:** los casos de marcha son estáticos, con el pico de fuerza vertical. No hay efectos
  dinámicos ni viscoelásticos.

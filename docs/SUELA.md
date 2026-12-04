# Suela paramétrica con relleno lattice zonificado

En el modo bilateral, la sección **6 · Suela paramétrica** genera la suela de cada pie para
imprimirla en MSLA con resina flexible (Resione F39). La forma exterior es siempre la de la
suela de referencia (`assets/sole_template_eu39_right.npz`). Lo que se calcula para cada
persona es la **talla** y el **relleno**.

- **Interfaz:** `http://127.0.0.1:8000/suela` (modo suela paramétrica; se entra desde el modo bilateral al terminar la simulación).

## Flujo: de la limpieza y el mapa de presión a la suela

1. **Modo bilateral** (`/bilateral`): escaneos → **Procesar ambos escaneos** (limpieza) →
   **Persona** (peso, reparto y **talla de calzado habitual**) → **Simular bipedestación
   bilateral** (mapa de presión).
2. Al terminar la simulación se activa, en la sección **6 · Suela paramétrica**, el botón
   **Entrar en modo suela paramétrica →**.
3. **Modo suela** (`/suela`, página propia que comparte la sesión): genera sola la suela de los
   dos pies con la limpieza y el mapa de presión de la sesión. Toma de cada pie:
   - regiones, línea MTF, altura del arco y presión;
   - longitud y anchura en carga.

   Si no se ha indicado la talla, la pide.
4. En el modo suela se pueden cambiar todos los parámetros (talla, capas, lattice, material y
   ley de rigidez) y regenerar. La vista 3D muestra cada capa por separado (*Ver solo el
   relleno* oculta las que lo recubren) y el mapa de diseño.
5. **Descargas:**
   - STL imprimible (también en OBJ);
   - STL de cada capa;
   - mapa de diseño (PNG) e informe (JSON);
   - un ZIP con todo, por pie o de los dos pies.

**Sin repetir la simulación:** el CSV de presiones exportado (*Presiones (CSV)*) contiene todo
lo necesario. Se carga en el modo suela (*CSV de presiones exportado*), o se pasa con `--csv` a
`cli_sole.py`, y la suela se genera desde él. También se puede abrir el modo suela con el pie
genérico, sin escaneo.

## 1. Talla y dimensiones

Al generar, el programa **pide la talla de calzado (EU) que suele usar la persona**. La suela se
escala a partir de la talla de la plantilla (EU 39) con el sistema París:

| Magnitud | Relación |
|---|---|
| Longitud de horma | `L = talla × 2/3 cm` (EU 39 → 260 mm) |
| Escala en longitud | `f_L = talla / 39` |
| Anchura en la bola | `W = W₃₉ + g · (talla − 39) + extra`, con `g` = 1,6 mm por talla (gradación industrial habitual) |
| Espesor | No cambia |
| Pie izquierdo | Imagen especular del derecho |

Con el pie simulado, el informe compara la talla indicada con la que corresponde al pie:
`talla = (longitud del pie en carga + holgura) / (2/3 cm)`, con una holgura de 15 mm. Si la
diferencia es mayor de una talla, avisa. También avisa si el antepié en carga es más ancho
que el interior útil de la suela; en ese caso hay que usar *Anchura añadida*.

## 2. Zonificación anatómica

Las regiones del pie salen de la simulación bilateral, ajustadas a la geometría del escaneo:

- talón medial y lateral;
- mediopié;
- cabezas metatarsianas (1.ª, 2.ª–3.ª y 4.ª–5.ª);
- hallux y dedos 2.º–5.º, con los ejes de las articulaciones metatarsofalángicas (MTF) de cada dedo.

El pie se coloca sobre la suela así:

- **A lo largo:** el borde del talón queda a 4 mm del interior de la copa.
- **En anchura:** la línea media del pie coincide con la de la suela entre el 10 % y el 60 % de su longitud.

Cada zona usa la celda adecuada a su función:

| Zona | Celda | Por qué |
|---|---|---|
| Talón | Diamante (red Schwarz D) | Dominada por flexión: absorbe el impacto con una curva suave |
| Mediopié | BCC + montantes verticales | Los montantes trabajan a compresión directa: rígida en vertical, sostiene el arco |
| Cabezas metatarsianas | Giroide (red) | Casi isótropa y flexible: acompaña el despegue |
| Dedos | BCC | Ligera y blanda |

Las transiciones entre celdas son continuas: los campos de las celdas se mezclan con una anchura
de transición de 6 mm. En la **línea de flexión MTF** (frente de las cabezas metatarsianas), la
rigidez se reduce (×0,7 por defecto en una banda de 8 mm) para que la suela flexione donde
flexiona el pie.

Sin simulación se usa un **pie genérico**: regiones por porcentajes de la longitud y presión
estática típica de bipedestación. El informe lo indica.

## 3. Rigidez a partir del mapa de presión

En cada punto de la suela:

1. **Presión de diseño.**
   - `P = f_carga · P_estática`, con `f_carga` = 1,5 por defecto (marcha frente a bipedestación).
   - En el arco medial que no toca el suelo, `P` es como mínimo `soporte_arco × presión media de contacto` (0,6 por defecto). Así se consigue un contacto total que sostiene el arco.
   - En el resto del mediopié, `P` es como mínimo la mitad de ese soporte. Hace de «cambrillón»: da rigidez a flexión y torsión entre el talón y el antepié.
   - En toda la suela, `P` es como mínimo el 15 % de la presión media de contacto.
2. **Deformación objetivo.**
   - `ε = ε_ref · (P / P_ref)^β`, limitada a [ε_mín, ε_máx].
   - Valores por defecto: ε_ref = 0,15, P_ref = 150 kPa, β = 0,5, ε entre 0,05 y 0,35.
3. **Módulo necesario.** `E* = P / ε = P^(1−β) · P_ref^β / ε_ref`.
4. **Densidad relativa.** Se obtiene invirtiendo la ley de Gibson–Ashby, `E*/Es = C · ρ̄ⁿ`, de modo que `ρ̄ = (E* / (C · Es))^(1/n)`.
5. **Límites de fabricación.** La densidad se limita a la que da barras de al menos 0,8 mm y poros de al menos 2 mm (drenaje de la resina), y al intervalo [0,12; 0,50].

Con **β > 0**, la deformación aumenta con la presión. Bajo los picos (calcáneo, cabezas
metatarsianas) la suela es más rígida en valor absoluto, pero cede proporcionalmente más, y la
carga se reparte hacia el tejido vecino (principio de contacto total). Con β = 0, la
deformación es la misma en toda la suela.

**Material.** El módulo `Es` sale de la dureza Shore A por la relación de Gent (1958):
`E (MPa) = 0,0981 (56 + 7,62336 S) / (0,137505 (254 − 2,54 S))`. Para F39 (Shore 60–75 A, 65
por defecto) da 4,4 MPa.

**Constantes de Gibson–Ashby.** C y n se han ajustado por elementos finitos para cada celda
(`python -m core.sole_lattice --calibrate`, resultados en
`assets/sole_lattice_calibration.json`):

- bloque de 2 × 2 × 2 celdas de 9 × 9 × 7,5 mm;
- hexaedros de 8 nodos con vóxel de 0,45 mm;
- compresión vertical del 1 % con caras laterales de simetría;
- tres densidades por celda y regresión log-log.

| Celda | C | n |
|---|---|---|
| Diamante | 0,85 | 1,99 |
| BCC + Z | 0,70 | 1,46 |
| Giroide | 1,90 | 2,56 |
| BCC | 0,75 | 2,01 |

El exponente de la BCC + Z (≈ 1,5) es el de una celda en la que domina la compresión de las
barras. El del resto (≈ 2) es el de las celdas dominadas por flexión, como predice
Gibson–Ashby.

El informe da, por zona:

- presión media;
- celda;
- densidad (media, mínima y máxima);
- módulo efectivo;
- deformación objetivo y deformación máxima conseguida con la densidad final.

El mapa de diseño (PNG) muestra la celda de cada zona, la densidad y la presión registrada.

**Altura de celda local.** Entre el piso de tracción y la cubierta caben `N = redondeo(h / 7,5)`
capas de celdas, con una altura local `h / N` (entre 0,6 y 1,4 veces la nominal). Así los nodos
apoyan en las dos caras, también en el antepié, donde la suela es más delgada.

## 4. Capas que recubren el relleno

La suela queda **totalmente cerrada** salvo por la cara superior. Cada capa se puede ocultar en
la vista 3D para ver el relleno, y también se exporta por separado.

| Capa | Por defecto | Función |
|---|---|---|
| Piso de tracción | 3,5 mm sobre las ranuras | Suela de rodadura |
| Pared lateral | 1,6 mm | Cierra los laterales |
| Anillo de pegado | 19 mm de ancho desde el canto, 3 mm macizo | La «dona» que sube por los laterales y avanza hacia el centro de la cara superior. Es la superficie donde se pega el corte del zapato y queda siempre cerrada y lisa |
| Cubierta superior | 1,2 mm, *perforada* | Zona de apoyo del pie |
| Relleno lattice | — | Zonificado según los apartados 2 y 3 |

La **cubierta superior** tiene tres opciones:

- **Perforada** (por defecto): ventanas de 5 mm en los centros de celda, a más de un radio + 1 mm del anillo. Por ellas se ve el lattice y drena la resina.
- **Abierta:** el lattice queda a la vista en toda la zona de apoyo.
- **Cerrada:** sin ventanas. No se recomienda en MSLA, porque la resina quedaría atrapada.

Las zonas más finas que 2,5 mm (bordes que suben, puntera) se hacen macizas. Las marcas del
molde de inyección de la suela de referencia (puntos de expulsión, surcos) se rellenan para que
la cara de apoyo quede plana.

## 5. Fabricación (MSLA)

- **Vacíos cerrados:** los huecos que no comunican con el exterior se rellenan (son pequeños; se informa de cuántos y de su volumen). El resto del relleno drena por la cubierta.
- **Restos y fragmentos:** se eliminan los restos de barra más finos que el mínimo y los fragmentos sueltos.
- **Malla:** marching cubes por bloques con soldadura exacta de las costuras. La malla es estanca, sin aristas no-variedad, y se comprueba al generarla.

Resoluciones disponibles:

| Resolución | Vóxel | Tiempo por pie | Memoria |
|---|---|---|---|
| Borrador | 0,6 mm | ≈ 20 s | — |
| Normal | 0,4 mm | ≈ 70 s | ≈ 2,6 GB |
| Fina | 0,3 mm | Varios minutos | ≈ 6 GB |

Para imprimir, oriente la suela con el piso de tracción hacia la placa, poca inclinación y los
soportes solo en el piso de tracción: así no entran en el lattice. La cubierta perforada queda
hacia la cuba y drena mientras se imprime.

## 6. Salidas (en inglés)

| Archivo | Contenido |
|---|---|
| `sole_<side>_printable.stl` | Suela completa para imprimir |
| `sole_<side>_outsole.stl` | Piso de tracción, para inspeccionar |
| `sole_<side>_sidewall.stl` | Pared lateral, para inspeccionar |
| `sole_<side>_glue_ring.stl` | Anillo de pegado, para inspeccionar |
| `sole_<side>_top_skin.stl` | Cubierta superior, para inspeccionar |
| `sole_<side>_lattice_infill.stl` | Relleno lattice, para inspeccionar |
| `sole_<side>_design.png` | Mapa de diseño |
| `sole_<side>_report.json` | Informe completo (talla, ajuste, zonas, ley de diseño, constantes, limpieza, malla, resina) |

Todos los parámetros están en `SoleParams` (`core/sole.py`) y se pueden cambiar desde la
interfaz o con `--param clave=valor`.

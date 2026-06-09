# Editor PDF — Organizador de Expedientes

Aplicación de escritorio para reorganizar páginas de documentos PDF: eliminar, reordenar y rotar páginas con una interfaz visual intuitiva.

## Características

- **Vista en miniaturas** — panel lateral con todas las páginas del PDF
- **Vista previa** — visualización de la página seleccionada a pantalla completa con zoom
- **Reordenar páginas** — arrastrar miniaturas o usar los botones Subir / Bajar
- **Eliminar páginas** — borrar una o varias páginas seleccionadas
- **Rotar páginas** — rotación en pasos de 90° (izquierda o derecha)
- **Arrastrar y soltar** — abrir PDFs arrastrándolos directamente a la ventana
- **Guardar / Guardar como** — escribe el resultado sin modificar el original

## Requisitos

- Python 3.8+
- PyQt5 >= 5.15
- PyMuPDF >= 1.23
- pikepdf >= 8.0

## Instalación y uso

```bash
# Clonar el repositorio
git clone <url-del-repositorio>
cd Eliminar_mover_pdf

# Lanzar (crea el entorno virtual automáticamente en el primer uso)
bash ejecutar.sh

# O bien, pasar un PDF directamente como argumento
bash ejecutar.sh documento.pdf
```

El script `ejecutar.sh` crea un entorno virtual `.venv`, instala las dependencias y lanza la aplicación.

## Atajos de teclado

| Acción | Atajo |
|---|---|
| Abrir PDF | `Ctrl+O` |
| Guardar | `Ctrl+S` |
| Guardar como | `Ctrl+Shift+S` |
| Seleccionar todo | `Ctrl+A` |
| Rotar izquierda | `Ctrl+L` |
| Rotar derecha | `Ctrl+R` |
| Eliminar página(s) | `Supr` |
| Mover arriba | `Ctrl+↑` |
| Mover abajo | `Ctrl+↓` |
| Ampliar | `Ctrl++` |
| Reducir | `Ctrl+-` |
| Ajustar a ventana | `Ctrl+0` |
| Tamaño real | `Ctrl+1` |
| Salir | `Ctrl+Q` |

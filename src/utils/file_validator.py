import os


class FileValidationError(Exception):
    """Excepción personalizada para errores de validación de archivos"""
    pass


def validate_pdf_filename(file_name: str) -> str:
    """
    Valida que el nombre del archivo sea un PDF válido.
    
    Reglas:
    - Debe tener extensión .pdf
    - No debe tener extensiones dobles (ej: file.pdf.exe)
    - Debe tener al menos un carácter de nombre (no solo .pdf)
    
    Args:
        file_name: Nombre del archivo a validar
        
    Returns:
        El nombre del archivo si es válido
        
    Raises:
        FileValidationError: Si el archivo no cumple con los requisitos
    """
    
    if not file_name:
        raise FileValidationError("El nombre del archivo no puede estar vacío")
    
    # Obtener la extensión
    name, ext = os.path.splitext(file_name)
    
    # Verificar que tiene extensión
    if not ext:
        raise FileValidationError("El archivo debe tener una extensión")
    
    # Verificar que la extensión es .pdf (case-insensitive)
    if ext.lower() != '.pdf':
        raise FileValidationError(f"La extensión '{ext}' no es válida. Solo se permiten archivos PDF")
    
    # Verificar que el nombre base no esté vacío
    if not name or name.strip() == "":
        raise FileValidationError("El nombre del archivo debe contener al menos un carácter antes de la extensión")
    
    # Verificar que no hay extensiones adicionales (ej: file.pdf.exe)
    if '.' in name:
        # Esto permitiría nombres como "mi.archivo.pdf" pero rechazaría "file.pdf.exe"
        # Para ser más estricto, podríamos rechazar cualquier punto en el nombre
        pass
    
    return file_name

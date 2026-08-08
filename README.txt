L4D2 ELO WEB READY V14 - Membresías, auditoría y cronología de sanciones

IMPORTANTE SOBRE DATASETS
-------------------------
Esta versión está pensada para actualizar el código sin reemplazar tus datos.
Tus temporadas, jugadores, partidas y registros están en la carpeta data/.

Si ya tienes una instalación con tus CSV migrados:
1. Haz backup de tu carpeta data/.
2. Reemplaza los archivos de código de esta versión encima de tu carpeta actual.
3. No reemplaces la carpeta data/ si quieres conservar tus datasets.

Si instalas desde cero y no existe data/, el programa la creará automáticamente con datos base.

EJECUCIÓN LOCAL
---------------
1. Ejecuta ejecutar_web.bat
2. Abre http://127.0.0.1:5000

CUENTA ADMIN
------------
Las cuentas Admin se gestionan mediante comandos seguros desde CMD.
Consulta COMO_USAR_ADMIN.txt para crear, listar y borrar administradores.
No edites password_hash manualmente en data/users.csv.

CAMBIOS V11
-----------
- Las sanciones ahora se pueden editar desde la sección Sanciones.
- Las sanciones ahora se pueden eliminar permanentemente desde la sección Sanciones.
- Moderadores y Admins pueden editar/eliminar sanciones.
- Al editar/eliminar una Penalización de Elo en la temporada actual, el Elo del jugador se corrige automáticamente.
- El comportamiento vigente de Partidas sin elo se describe en V14: sus usos se enlazan por ID y se reproducen cronológicamente.

CAMBIOS V12
-----------
- Editar una partida conserva su ID y fecha originales.
- La partida editada usa el Elo existente justo antes de esa partida.
- Se recalculan en orden la partida editada y todas las posteriores de su temporada.
- Las sanciones de Elo y soft resets se respetan en su posición cronológica.
- Cada partida nueva guarda la versión de cálculo y una copia de las reglas usadas.
- Las temporadas antiguas sin copia de reglas quedan protegidas en solo lectura.
- El ganador de campaña debe coincidir con la suma de puntajes.
- Eliminar un usuario o cambiar su contraseña revoca las sesiones abiertas.
- wsgi.py exige una clave de sesión persistente cuando L4D2_ENV=production.

CAMBIOS V13
-----------
- La Administración ya no permite editar directamente el Elo de un jugador.
- Sanciones centraliza tanto Penalización de Elo como Bonificación de Elo.
- Crear, editar o eliminar un ajuste de Elo reconstruye en orden todos los eventos posteriores de su temporada.
- Partidas, ajustes de Elo y soft resets comparten una sola cronología determinista.
- Los campos numéricos rechazan valores vacíos no permitidos, NaN, Infinity, decimales donde se requiere un entero y valores fuera de rango con el mensaje "Valor inválido".
- La temporada seleccionada se guarda por sesión; un usuario no cambia la vista de los demás.
- Las temporadas son independientes: cada una se reconstruye desde su propio snapshot inicial y nunca modifica el inicio de una temporada posterior.
- Las partidas legacy se ocultan como no editables mientras no estén actualizadas. El dataset actual no contiene partidas legacy.
- Los potenciadores se conservan por membresía de temporada, incluso cuando el jugador ya no existe en la lista global.
- tests/test_regressions.py usa fixtures pequeñas, deterministas y restauradas antes de cada prueba.
- migrate_timeline_v13.py aplica la migración idempotente y audit_integrity_v13.py verifica los CSV sin modificarlos.

CAMBIOS V14
-----------
- El almacenamiento continúa siendo CSV. Esta versión no crea ni conecta PostgreSQL.
- Cada uso de "Partidas sin elo" guarda el sanction_id exacto que consumió.
- Una sanción creada después de una partida nunca se aplica retroactivamente al editarla.
- Crear, editar o borrar sanciones sin ELO reconstruye los usos posteriores en orden cronológico.
- season_players.csv conserva la membresía, Elo inicial y fecha de ingreso por temporada.
- Los jugadores eliminados globalmente siguen disponibles al editar sus partidas históricas.
- Un jugador actual que nunca perteneció a una temporada no puede inyectarse en su historial.
- Mapas ignora season_id enviado por el navegador y usa la temporada de la sesión; los booleanos inválidos se rechazan.
- Las lecturas de mapas, sanciones y potenciadores ya no reparan ni reescriben CSV.
- Las contraseñas nuevas de Admin y Moderador requieren al menos 8 caracteres.
- COMO_USAR_ADMIN.txt documenta crear, ver y borrar administradores desde CMD.
- audit_log.csv registra usuario, fecha, hora y tipo de cada cambio persistente.
- migrate_v14.py actualiza únicamente la estructura de los CSV; audit_integrity_v14.py los valida en modo solo lectura.

CONFIGURACIÓN PARA PRODUCCIÓN
----------------------------
- Define L4D2_ENV=production.
- Define L4D2_SECRET_KEY con una clave aleatoria persistente de al menos 32 caracteres.
- L4D2_COOKIE_SECURE se activa por defecto en producción.
- Puedes montar los datos fuera del código mediante L4D2_DATA_DIR.

CAMBIOS V10 CONSERVADOS
----------------------
- Nueva sección Sanciones en el menú lateral.
- Acceso a Sanciones para Moderadores y Admins.
- Cuatro tipos de sanciones:
  1. Partidas sin elo.
  2. Penalización de Elo.
  3. Bonificación de Elo.
  4. Penalización de Puntaje.
- Partidas sin elo:
  - El jugador puede jugar normalmente.
  - Solo conserva pérdidas automáticas de Elo.
  - Las ganancias automáticas no se cuentan.
  - Los ajustes manuales sí se aplican normalmente, incluso si son positivos.
  - Al registrar una partida, se descuenta 1 uso de la sanción.
  - Al editar o borrar una partida, se ajustan los usos automáticamente.
- Penalización de Elo:
  - Resta Elo en la fecha registrada y recalcula los eventos posteriores.
  - Queda registrada en el historial de sanciones.
  - Aparece en la evolución de Elo del perfil del jugador.
- Bonificación de Elo:
  - Agrega Elo en la fecha registrada y recalcula los eventos posteriores.
  - Usa el mismo historial y controles que una penalización.
- Penalización de Puntaje:
  - Queda como registro administrativo en texto.
  - La resta de puntos se gestiona manualmente en el registro de partida.
- Dashboard:
  - Agregado historial de últimas sanciones.
- Perfil de jugador:
  - Estado de sanciones activas.
  - Historial completo de sanciones del jugador.
  - Las penalizaciones y bonificaciones de Elo aparecen en la evolución cronológica.
- Historial de partidas:
  - Muestra si una partida aplicó sanción de “sin elo”.
  - Muestra cuánto Elo automático fue removido por esa sanción.
- Nuevo CSV automático:
  - data/sanctions.csv

CAMBIOS CONSERVADOS
-------------------
- Login con roles: Usuario, Moderador y Admin.
- Sistema de temporadas/datasets.
- Perfil de jugador con evolución de Elo.
- Historial editable por Moderador/Admin.
- Potenciadores de Elo x2 con 5 usos por temporada.
- Sistema de mapas por temporada.
- Sección Información editable con Markdown.
- Administración de jugadores, soft reset, reglas y moderadores.
- CSV como almacenamiento principal.

RECOMENDACIÓN PARA ACTUALIZAR
-----------------------------
Para actualizar sobre una versión ya usada, copia todo excepto la carpeta data/.
Antes de actualizar la estructura de CSV existentes, crea una copia recuperable
de data/. Ejecuta primero "python migrate_v14.py" para validar sin escribir y,
si todo es correcto, "python migrate_v14.py --apply" una sola vez. Después
ejecuta "python audit_integrity_v14.py".

Esto prepara relaciones para una migración futura, pero no migra a PostgreSQL.

NOTA SOBRE SANCIONES
--------------------
La app crea data/sanctions.csv automáticamente si no existe.
No necesitas crear el archivo manualmente.

Importante: cada partida enlaza la sanción exacta que utilizó. Si una sanción se
edita o elimina, el sistema recalcula cronológicamente solo desde la fecha de ese
evento dentro de la misma temporada.

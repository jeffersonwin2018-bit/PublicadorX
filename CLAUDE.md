# PublicadorX · Guía para Claude Code

Estudio privado de publicación de video en varias redes, en español. Lee [ARCHITECTURE.md](ARCHITECTURE.md) antes de tocar el envío o la aprobación, e [INTEGRATIONS.md](INTEGRATIONS.md) antes de tocar un conector. El estado real está en [TODO.md](TODO.md).

## Reglas del propietario

- Prioridad 1, Xapiensys (ventas). Prioridad 2, Jinfax (personal).
- **Solo el propietario aprueba, desde la web.** Ningún agente, herramienta MCP, prueba ni script puede aprobar contenido real. Toda edición retira la aprobación.
- Nunca se mezclan contenido, credenciales, cuentas o cachés entre sistemas. Toda consulta filtra por `brand`.
- **No hay autorización para publicar un video de prueba.** No uses cuentas reales para probar envíos.
- Nunca pidas secretos por chat ni los escribas en el repositorio, registros o respuestas de la API.
- No muestres una cuenta como conectada sin identidad confirmada por su API, ni un envío a bandeja como publicado.
- Nunca inventes métricas. Lo que no se sabe es `NULL` y «—».
- No añadas servicios de pago ni piezas nuevas de infraestructura sin preguntar.
- No uses para YouTube la cuenta anterior que se reportó suspendida. El canal principal lo administra la cuenta cuyo usuario empieza por infajefferson.
- No expongas el servidor sin `PX_PUBLIC_URL`, HTTPS y código de instalación.

## Trabajar

```bash
./iniciar.sh
tests/run.sh
```

- Python 3.12, un solo proceso. Interfaz en módulos JS nativos, sin compilar.
- La CSP prohíbe scripts y estilos en línea: crea nodos con `h()` de `web/js/ui.js`, nunca con `innerHTML`.
- Cambios de esquema: añade una migración en `db.py`; no edites las anteriores. Los disparadores de aprobación no se relajan para que pase una prueba.
- Un conector nuevo hereda de `connectors/base.py` y declara sus límites en `platforms.py`. Lanza `Uncertain` si no consta si la red publicó.
- Las redes se simulan con `Provider` de `tests/base.py`.
- Revisa en el navegador cualquier cambio visual, en claro, oscuro y móvil.
- Actualiza `CHANGELOG.md`, `TODO.md` e `INTEGRATIONS.md` cuando cambie el estado de algo.

## Instalación original del propietario

En su equipo hay una carpeta `.data` con `master.key` y el cliente de Google **PublicadorX Estudio** para ambos sistemas. Hay que conservarla: la migración la aprovecha. El repositorio no contiene ningún dato de esa carpeta.

# Jarvis para Windows

Asistente de escritorio en español. Recibe órdenes por voz o texto, controla aplicaciones, volumen, brillo y música, y permite trabajar con archivos. El proceso de Python sirve la interfaz de React en [127.0.0.1:8765](http://127.0.0.1:8765/).

## Antes de empezar

- Usa Windows de 64 bits, PowerShell, micrófono y salida de audio. Habilita el acceso al micrófono para aplicaciones de escritorio.
- Instala Git, [uv](https://docs.astral.sh/uv/) y Node.js con npm. Se probó la compilación con Node.js 26.13.1. Si usas Node.js 22, elige 22.13 o posterior.
- Conéctate a Internet para descargar Python 3.13, las dependencias y los modelos de voz. Reserva varios GB de espacio. El instalador incluye bibliotecas CUDA. Whisper intenta cargar `large-v3-turbo` en una GPU NVIDIA y, si falla, intenta `small` en CPU.

### Configura al menos un motor de conversación

**Claude Code** es la primera opción. Instálalo, abre `claude` en PowerShell e inicia sesión. Comprueba que acepte una consulta y sal de la sesión. Jarvis busca el ejecutable en el PATH y usa el modelo `haiku`.

**Ollama** sirve como alternativa local y como respaldo. Con Ollama instalado y en marcha, descarga el modelo y comprueba que aparezca en la lista.

```powershell
ollama pull qwen3.5:4b
ollama list
```

Si Ollama no está activo, ejecuta `ollama serve` en otra terminal. Jarvis consulta `http://127.0.0.1:11434`. Las órdenes rápidas como «sube el volumen» se procesan directamente.

## Instalar y abrir

Abre PowerShell en la carpeta donde quieres guardar el proyecto.

```powershell
git clone https://github.com/RomeroG05/Asistente-.git Jarvis
Set-Location .\Jarvis
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\instalar_inicio.ps1
```

El script crea `.venv`, instala las dependencias de `requirements.txt` con las versiones de `requirements.lock` y compila la interfaz si falta `ui/dist/index.html`. Crea el acceso directo **Jarvis** en el escritorio y abre el asistente. Para instalar sin abrir, agrega `-NoAbrir` al último comando. El cambio de política de PowerShell se limita a ese proceso.

1. Espera a que se carguen los modelos. Si la ventana no aparece, abre [la interfaz local](http://127.0.0.1:8765/).
2. Cuando esté listo, escribe «¿Qué hora es?» para probar la conversación. Puedes escribir con la escucha apagada.
3. Pulsa **Iniciar** y prueba «abre el bloc de notas». **Apagar** cierra el micrófono y deja el servidor disponible.
4. En **Configuración** puedes cambiar la voz, la sensibilidad y los atajos. El atajo inicial para silenciar es `Ctrl+Alt+J`. Si quieres recuperar los ajustes de esta versión, copia `ajustes.example.json` a `ajustes.json` antes de abrir Jarvis. El ejemplo usa `Ctrl+Alt+Z`.

Por defecto atiende órdenes sin exigir una palabra de activación. Activa la opción de decir «Jarvis» para reducir activaciones accidentales. El modo de doble aplauso es opcional y lanza un saludo con música de Spotify.

En los siguientes arranques usa el acceso directo. Para ver los mensajes en la consola, cierra primero la instancia anterior y ejecuta desde la raíz del proyecto lo siguiente.

```powershell
.\.venv\Scripts\python.exe .\clap_wake.py
```

Puedes detener esa ejecución con `Ctrl+C`. Si Jarvis ya estaba abierto, una segunda ejecución solo muestra la interfaz.

## Spotify opcional

Para la música de los aplausos, instala Spotify de escritorio e inicia sesión. Para controlar otros dispositivos con Spotify Connect, el código requiere Premium y una aplicación de desarrollador.

1. Registra exactamente `http://127.0.0.1:8765/spotify/callback` como URI de redirección.
2. Guarda solo el **Client ID** en `spotify_client_id.txt`, junto a `spotify_api.py`, o define la variable de entorno `SPOTIFY_CLIENT_ID` antes de iniciar Jarvis. La variable tiene prioridad. El flujo PKCE prescinde del secreto de cliente.
3. Reinicia Jarvis y acepta el permiso en el navegador. Puedes volver a abrir [el inicio de sesión de Spotify](http://127.0.0.1:8765/spotify/login).

Sin el identificador, la integración con la API queda desactivada. Cada instalación debe obtener su propio token.

## Diagnóstico y mantenimiento

| Síntoma | Qué comprobar |
| --- | --- |
| No aparece la ventana | Ejecuta desde la consola y revisa `Get-Content .\clap_wake.log -Tail 40`. Comprueba que el puerto 8765 esté libre antes de arrancar. |
| El micrófono no responde | Comprueba el dispositivo predeterminado y los permisos de Windows. Con Jarvis detenido, ejecuta `.\.venv\Scripts\python.exe .\clap_wake.py --calibrate`. Termina con `Ctrl+C`. |
| Responde a órdenes rápidas, pero no conversa | Prueba `claude` o comprueba que `ollama list` incluya `qwen3.5:4b`. |
| La interfaz quedó desactualizada | Desde la raíz ejecuta `npm.cmd --prefix ui ci` y después `npm.cmd --prefix ui run build`. Reinicia Jarvis. |

Para desarrollar la interfaz, con Python en marcha ejecuta `npm.cmd --prefix ui run dev`. Vite usa el puerto 5173 y reenvía `/ws` al servidor de Python.

### Privacidad y desinstalación

Whisper transcribe localmente. Claude Code puede recibir consultas y contexto de archivos. La voz de Edge TTS usa un servicio en línea y el código incluye una alternativa con Windows SAPI. Los registros pueden contener transcripciones y rutas personales. Revisa su contenido antes de compartirlos. Mantén el servidor en la interfaz local.

Para detener la instancia del acceso directo y quitar los accesos de Jarvis, ejecuta desde la raíz del proyecto lo siguiente.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\instalar_inicio.ps1 -Quitar
```

Si lo abriste en una consola, detenlo ahí con `Ctrl+C`. El script conserva la carpeta del proyecto. Una vez verificado tu respaldo, puedes eliminar esa carpeta para retirar el entorno virtual, la interfaz compilada, los ajustes, las cachés propias y el token local. Los modelos descargados, las cachés compartidas y los programas instalados por separado pueden seguir siendo necesarios para otras aplicaciones.

# NEXUS-GREEN

Pantalla de bloqueo para Linux Mint 22.3 Cinnamon, con reloj, clima, carátula de la música y controles de reproducción.

> **Antes de instalar:** esto modifica la pantalla de bloqueo. Si algo falla, podrías tener que restaurarla desde una terminal. Pruébalo primero en una máquina virtual.

## Cómo se usa

1. Instálalo siguiendo la sección de [Instalación](#instalación).
2. Bloquea la pantalla con `Super + L` o desde el menú.
3. Para el clima, abre **NEXUS Weather** desde el menú, busca tu ciudad y márcala con una estrella. La primera ciudad con estrella es la que se muestra cuando el widget está cerrado.
4. La música se controla desde la pantalla de bloqueo, si tienes un reproductor abierto (Firefox, VLC, Rhythmbox, etc.).

## Requisitos

- Linux Mint 22.3 con Cinnamon.
- Conexión a internet para el clima.
- Recomendado: el tema de iconos Papirus, para ver los mismos iconos de las capturas:

  ```bash
  sudo apt install papirus-icon-theme
  ```

## Instalación

> Estado: en desarrollo. Las instrucciones se completarán cuando haya una versión probada.

## Restaurar la pantalla de bloqueo original

Si quieres volver al original:

```bash
sudo apt install --reinstall cinnamon-screensaver
killall cinnamon-screensaver
```

## Problemas comunes

- **El clima dice «Configura una ciudad»:** abre NEXUS Weather y marca una ciudad con estrella.
- **Los iconos se ven distintos:** instala Papirus o elige otro tema de iconos. El screensaver usa el tema activo.
- **No aparece la barra de progreso de la música:** el reproductor debe exponer posición y duración por MPRIS. Algunos navegadores no lo hacen.

## Créditos y licencia

NEXUS-GREEN es una modificación de `cinnamon-screensaver` 6.6.3, incluido en Linux Mint 22.3. El proyecto original es de Linux Mint y sus autores, y se distribuye bajo GPL-2.0 o posterior. Consulta `LICENSE` y `NOTICE`.

Los iconos de Papirus pertenecen a sus autores (GPL-3). Este proyecto no los incluye: solo recomienda instalarlos desde su repositorio oficial.

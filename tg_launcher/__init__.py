from .dpi import set_dpi_awareness

# Must run before any window/screenshot calls so GetClientRect and ImageGrab
# use the same (physical) pixel coordinates on scaled displays.
set_dpi_awareness()
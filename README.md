# LayerWeave

**MMU3 Interlace Post-Processor**

A G-code post-processor for **Prusa MMU3** that enables vertical color interlacing by converting virtual tools into alternating real tools per layer.

> **Note (June 2026):** PrusaSlicer 2.9.6+ now includes ColorMix, which provides this functionality natively. LayerWeave remains useful for older setups, other slicers, or understanding the underlying technique. This project is preserved for historical reference as an early independent implementation of layer-based color interlacing.

## Background

This project began in **November 2025**, before Prusa FullSpectrum or any other commercial layer-interlacing system was publicly released. The goal was to achieve color blending and interlacing effects on MMU3 by alternating between filaments on successive layers.

### Inspiration

The concept draws from two sources:

**Atari 800 Artifact Colors** — The Atari 800's commonly used graphics mode only supported four colors per scan line, but clever programmers discovered that rapid vertically timed color switching created "artifact colors", By alternating pixels faster than the TV could resolve, they produced additional colors beyond the hardware's native palette. The colors shimmered and vibrated, but it worked. LayerWeave applies the same principle vertically: alternate colors faster than the eye resolves individual layers.

**Bambu Lab's Interlaced Supports** — Bambu's slicer generates color-interlaced support structures that blend visually. Ironically, they had the capability for full interlaced color printing in their hands but never extended it to actual model geometry. LayerWeave takes that concept and runs with it.

### Why Virtual Toolheads?

The MMU3 supports 5 physical filament slots (T0-T4), but PrusaSlicer allows defining additional extruders. By assigning objects to these "virtual" toolheads (T5, T6, etc.) and using a post-processor to translate them to real tools, you can create blended color effects that aren't natively supported.

### Why We Stopped

Our MMU3 proved too unreliable for production use despite extensive tuning. However, many users have their MMU3 units running smoothly—if that's you, this tool may be exactly what you need.

This same technique should work with the MMU2s, as well as 12 filament MMU units.

## What It Does

This script creates a **striped/interlaced color effect** by automatically switching between two filaments on alternating layers:

- **Odd layers** (1, 3, 5...): Print with T0 (e.g., white filament)
- **Even layers** (2, 4, 6...): Print with T1 (e.g., black filament)

The concept extends beyond just T5→T0/T1. On a 5-color MMU3, you could define:

| Virtual Tool | Alternates Between | Effect |
|--------------|-------------------|--------|
| T5 | T0 ↔ T1 | White/Black interlace |
| T6 | T0 ↔ T2 | White/Red interlace |
| T7 | T1 ↔ T3 | Black/Blue interlace |
| T8 | T2 ↔ T3 | Red/Blue interlace |
| T9 | T0 ↔ T1 ↔ T2 | Three-color cycle |

The post-processor translates these virtual assignments into real tool changes with proper purge/prime sequences.

The script also generates its own **wipe tower** to handle purging and priming during tool changes, replacing PrusaSlicer's built-in wipe tower.

![Interlace Effect Example](docs/interlace-example.jpg)
*(Add your own example image)*

## Features

- ✅ Converts virtual tool T5 → alternating T0/T1 per layer
- ✅ Creates custom wipe tower with configurable size and location
- ✅ Proper purge/prime sequences for clean color transitions
- ✅ Works with PrusaSlicer and Prusa MMU3
- ✅ Configurable extrusion rates, speeds, and tower dimensions

## Requirements

- Python 3.6+
- Prusa printer with MMU3 (or MMU2S)
- PrusaSlicer

## Installation

```bash
git clone https://github.com/obregoru/LayerWeave.git
cd LayerWeave
```

No dependencies required - just Python standard library.

## Usage

### Basic Usage

```bash
python layerweave.py input.gcode output.gcode
```

Or let it auto-name the output:

```bash
python layerweave.py myprint.gcode
# Creates: myprint_interlaced.gcode
```

### As PrusaSlicer Post-Processing Script

1. In PrusaSlicer, go to **Print Settings → Output options → Post-processing scripts**
2. Add the full path to the script:
   ```
   /path/to/layerweave.py
   ```

## PrusaSlicer Configuration

### Required Settings

1. **Define 6 extruders** (T0-T5) in Printer Settings
   - T0-T4: Your real filaments
   - T5: Virtual tool for interlacing

2. **Assign T5 to your interlaced object**
   - Right-click object → "Change extruder" → Extruder 6 (T5)

3. **Disable PrusaSlicer's wipe tower**
   - Print Settings → Multiple Extruders → Wipe tower → OFF

4. **Clear custom tool change G-code** (if any)
   - Printer Settings → Custom G-code → Tool change G-code → Leave empty

### Recommended Settings

- **Layer height**: 0.2mm works well
- **First layer**: Use a solid color (T0 or T1), not T5

## Configuration

Edit the `Config` class in the script to adjust settings:

```python
@dataclass
class Config:
    # Interlacing tools
    virtual_tool: int = 5       # T5 triggers interlacing
    mix_tool_even: int = 0      # Tool for even layers
    mix_tool_odd: int = 1       # Tool for odd layers
    
    # Tower location (adjust for your bed size)
    tower_x1: float = 5.0       # Left edge
    tower_x2: float = 125.0     # Right edge (120mm wide)
    tower_y1: float = 170.0     # Front of tower
    tower_y2: float = 210.0     # Back of tower
    
    # Purge/prime amounts
    purge_length: float = 15.0  # mm of filament
    prime_length: float = 15.0  # mm of filament
    
    # Extrusion rate (lower = thinner lines)
    extrusion_multiplier: float = 0.02
```

### Tuning Tips

| Problem | Solution |
|---------|----------|
| Tower too thick/noisy | Reduce `extrusion_multiplier` (try 0.015) |
| Tower lines not sticking | Increase `extrusion_multiplier` (try 0.03) |
| Not enough purging | Increase `purge_length` and `prime_length` |
| Tower in the way | Adjust `tower_x1/x2` and `tower_y1/y2` |

## How It Works

1. **Parses G-code** looking for tool change commands (T#)
2. **Detects T5** and enters "interlace mode"
3. **On each layer change** while in interlace mode:
   - Determines correct tool (T0 or T1) based on layer number
   - Generates tower purge sequence for outgoing filament
   - Issues tool change command
   - Generates tower prime sequence for incoming filament
4. **Skips slicer's purge code** since we handle it ourselves
5. **Exits interlace mode** when a non-T5 tool is requested

### Why We Built Our Own Wipe Tower

PrusaSlicer's built-in wipe tower doesn't understand virtual tools. When we inject alternating T0/T1 commands for a T5 object, the slicer's purge sequences would reset or conflict with our filament swaps — it expected specific tools at specific times and would generate incorrect purge moves.

By creating our own tower, we have full control over:
- When purging happens (after our injected tool changes, not the slicer's expected ones)
- How much filament is purged/primed
- Where the tower is located (avoiding the intro line at the front of the bed)

## File Structure

```
LayerWeave/
├── layerweave.py    # Main script
├── README.md            # This file
├── LICENSE              # MIT License
└── examples/            # Example G-code files
    └── ...
```

## Troubleshooting

### "X-axis crash" or excessive noise
- Reduce `extrusion_multiplier` (too much material being deposited)
- Increase tower width (`tower_x2`)

### First layer of new color doesn't stick
- Increase `prime_length`
- Check that tower Z matches print Z

### Tower collides with intro line
- Move tower to back of bed (increase `tower_y1` and `tower_y2`)

### T5 commands still in output
- Check that your object is actually assigned to T5 in PrusaSlicer
- Verify the script is running (check for header comments in output)

## Contributing

Pull requests welcome! Please:
- Test on your own printer first
- Include example G-code if reporting bugs
- Follow existing code style

### Extending for More Virtual Tools

The current implementation only handles T5→T0/T1. To add more virtual tool mappings (T6, T7, etc.), you'd modify the `process_gcode()` function to recognize additional virtual tools and define their alternation patterns. PRs welcome!

### A Note on MMU3 Reliability

This project was shelved due to MMU3 reliability issues on our specific hardware. If your MMU3 is well-tuned and running reliably, this tool should work great. Common MMU3 tuning areas:
- Filament path friction (PTFE tubes, fittings)
- Extruder tension and gear condition  
- Filament tip shaping settings
- Buffer/rewinder setup

## License

**Free for personal use, modification, and distribution.**

Commercial sale or integration requires permission. See [LICENSE](LICENSE) for details.

## Credits

Developed by [Ruben Obregon](https://github.com/obregoru) / [Burvill Consulting](https://burvill.com)

Originally developed November 2025, prior to any commercial layer-interlacing systems.

Built with assistance from Claude (Anthropic).

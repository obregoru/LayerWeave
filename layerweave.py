#!/usr/bin/env python3
"""
LayerWeave - MMU3 Interlace Post-Processor

A G-code post-processor for Prusa MMU3 that enables vertical color interlacing 
by converting a virtual tool (T5) into alternating real tools (T0/T1) per layer.

Inspired by Atari 800 artifact colors and Bambu Lab's interlaced supports.
Developed November 2025, before commercial layer-interlacing systems.

Features:
- Creates its own wipe tower (ignores slicer's wipe tower)
- Handles all tool changes with proper purge/prime sequences
- Replaces T5 with alternating T0/T1 for layer-by-layer interlacing
- Configurable tower location, size, and extrusion settings

Usage:
    python mmu3_interlace.py input.gcode [output.gcode]

For PrusaSlicer setup, see README.md

Author: Ruben Obregon / Burvill Consulting
License: Free for personal use. Commercial use requires permission.
"""

import re
import sys
import os
from dataclasses import dataclass
from typing import List, Optional


# =============================================================================
# CONFIGURATION - Adjust these settings for your printer/setup
# =============================================================================

@dataclass
class Config:
    """Configuration for the post-processor. Modify these values as needed."""
    
    # --- Interlacing Settings ---
    virtual_tool: int = 5       # Tool number that triggers interlacing (T5)
    mix_tool_even: int = 0      # Tool for even layers (T0)
    mix_tool_odd: int = 1       # Tool for odd layers (T1)
    
    # --- Wipe Tower Location ---
    # Position at back of bed to avoid intro line at front
    # Adjust for your bed size (these work for Prusa MK3S 250x210)
    tower_x1: float = 5.0       # Left edge X
    tower_x2: float = 125.0     # Right edge X (120mm wide)
    tower_y1: float = 170.0     # Front edge Y (near back of bed)
    tower_y2: float = 210.0     # Back edge Y
    
    # --- Purge/Prime Amounts ---
    # Amount of filament (in mm) to extrude for purging/priming
    purge_length: float = 15.0  # Filament to purge outgoing tool
    prime_length: float = 15.0  # Filament to prime incoming tool
    
    # --- Tower Print Settings ---
    line_spacing: float = 0.8   # Gap between purge lines (mm)
    print_speed: int = 2400     # Tower print speed (mm/min)
    travel_speed: int = 9000    # Travel move speed (mm/min)
    
    # --- Extrusion Rate ---
    # mm of filament per mm of travel
    # Lower = thinner lines, less buildup
    # 0.02 works well for 0.4mm nozzle, 0.2mm layers
    extrusion_multiplier: float = 0.02
    
    # --- Retraction ---
    retract_length: float = 1.0  # Retraction distance (mm)
    retract_speed: int = 2400    # Retraction speed (mm/min)
    
    # --- Z Hop ---
    z_hop: float = 0.8           # Z lift during travel (mm)


# =============================================================================
# TOWER STATE
# =============================================================================

@dataclass 
class TowerState:
    """Tracks wipe tower state during processing."""
    cursor_y: float = 5.0       # Current Y position on tower
    current_z: float = 0.2      # Current layer Z height
    layer_num: int = 0          # Current layer number
    e_pos: float = 0.0          # Current extruder position
    
    def reset_for_layer(self, z: float, config: Config):
        """Reset cursor position for a new layer."""
        self.cursor_y = config.tower_y1
        self.current_z = z
        self.layer_num += 1


def fmt(val: float) -> str:
    """Format float for G-code (removes trailing zeros)."""
    return f"{val:.3f}".rstrip('0').rstrip('.')


# =============================================================================
# TOWER PRINTING
# =============================================================================

def generate_tower_section(tower: TowerState, config: Config, 
                           filament_amount: float, label: str) -> List[str]:
    """
    Generate G-code to print a purge/prime section on the tower.
    
    Prints a zigzag pattern of lines, extruding the specified amount
    of filament. Updates tower state in place.
    
    Args:
        tower: Current tower state
        config: Configuration settings
        filament_amount: mm of filament to extrude
        label: Label for G-code comments
        
    Returns:
        List of G-code lines
    """
    lines = []
    
    line_length = config.tower_x2 - config.tower_x1
    e_per_mm = config.extrusion_multiplier
    e_per_line = line_length * e_per_mm
    
    # Calculate lines needed
    num_lines = max(1, int(filament_amount / e_per_line))
    
    # Check if we have room on tower
    space_needed = num_lines * config.line_spacing
    if tower.cursor_y + space_needed > config.tower_y2:
        lines.append(f"; Tower full, resetting Y cursor\n")
        tower.cursor_y = config.tower_y1
    
    lines.append(f"\n; >>> {label}: ~{filament_amount}mm filament, {num_lines} lines <<<\n")
    
    # Retract for travel to tower
    tower.e_pos -= config.retract_length
    lines.append(f"G1 E{fmt(tower.e_pos)} F{config.retract_speed}\n")
    
    # Z hop
    lines.append(f"G1 Z{fmt(tower.current_z + config.z_hop)} F1000\n")
    
    # Travel to tower start
    lines.append(f"G1 X{fmt(config.tower_x1)} Y{fmt(tower.cursor_y)} F{config.travel_speed}\n")
    
    # Lower to print height
    lines.append(f"G1 Z{fmt(tower.current_z)} F1000\n")
    
    # Unretract
    tower.e_pos += config.retract_length
    lines.append(f"G1 E{fmt(tower.e_pos)} F{config.retract_speed}\n")
    
    # Print zigzag pattern
    direction = 1  # 1 = left to right, -1 = right to left
    y = tower.cursor_y
    
    for i in range(num_lines):
        # Print line
        if direction == 1:
            target_x = config.tower_x2
        else:
            target_x = config.tower_x1
        
        tower.e_pos += e_per_line
        lines.append(f"G1 X{fmt(target_x)} Y{fmt(y)} E{fmt(tower.e_pos)} F{config.print_speed}\n")
        
        # Move to next line (if not last)
        if i < num_lines - 1:
            y += config.line_spacing
            tower.e_pos += config.line_spacing * e_per_mm
            lines.append(f"G1 Y{fmt(y)} E{fmt(tower.e_pos)} F{config.print_speed}\n")
        
        direction *= -1
    
    # Update cursor for next section
    tower.cursor_y = y + config.line_spacing * 2
    
    lines.append(f"; <<< END {label} <<<\n")
    
    return lines


def generate_tower_exit(tower: TowerState, config: Config) -> List[str]:
    """Generate G-code to exit tower cleanly after purge/prime."""
    lines = []
    
    # Retract
    tower.e_pos -= config.retract_length
    lines.append(f"G1 E{fmt(tower.e_pos)} F{config.retract_speed}\n")
    
    # Z hop to safe height
    lines.append(f"G1 Z{fmt(tower.current_z + config.z_hop)} F1000\n")
    
    # Reset E for clean handoff to slicer code
    lines.append("G92 E0\n")
    tower.e_pos = 0.0
    
    return lines


# =============================================================================
# TOOL CHANGE HANDLING
# =============================================================================

def do_tool_change(output_lines: List[str], tower: TowerState, config: Config,
                   current_tool: Optional[int], new_tool: int, reason: str) -> None:
    """
    Perform a complete tool change sequence with tower purge/prime.
    
    Sequence:
    1. Purge outgoing filament (if a tool is loaded)
    2. Issue tool change command (T#)
    3. Prime incoming filament
    4. Exit tower cleanly
    """
    
    output_lines.append(f"\n; ========== TOOL CHANGE: {reason} ==========\n")
    
    # Step 1: PURGE outgoing filament (if we have one loaded)
    if current_tool is not None:
        output_lines.append(f"; STEP 1: Purge outgoing T{current_tool}\n")
        purge_lines = generate_tower_section(
            tower, config, 
            config.purge_length, 
            f"PURGE T{current_tool}"
        )
        output_lines.extend(purge_lines)
    
    # Step 2: Issue tool change command
    output_lines.append(f"; STEP 2: Tool change command\n")
    output_lines.append(f"T{new_tool}\n")
    output_lines.append("M400 ; Wait for tool change complete\n")
    output_lines.append("G4 S1 ; Settle time\n")
    
    # Step 3: PRIME incoming filament
    output_lines.append(f"; STEP 3: Prime incoming T{new_tool}\n")
    prime_lines = generate_tower_section(
        tower, config,
        config.prime_length,
        f"PRIME T{new_tool}"
    )
    output_lines.extend(prime_lines)
    
    # Step 4: Exit tower cleanly
    output_lines.append("; STEP 4: Exit tower\n")
    exit_lines = generate_tower_exit(tower, config)
    output_lines.extend(exit_lines)
    
    output_lines.append("; ========== END TOOL CHANGE ==========\n\n")


# =============================================================================
# G-CODE PROCESSING
# =============================================================================

def process_gcode(input_lines: List[str], config: Config) -> List[str]:
    """
    Process G-code file, handling tool changes and T5 interlacing.
    
    Args:
        input_lines: Lines from input G-code file
        config: Configuration settings
        
    Returns:
        Processed G-code lines
    """
    output_lines = []
    
    tower = TowerState()
    tower.cursor_y = config.tower_y1
    
    current_tool: Optional[int] = None
    interlace_active = False
    tool_change_count = 0
    
    # Regex for tool commands
    tool_pattern = re.compile(r'^T(\d+)(?:\s*;.*)?$')
    
    i = 0
    while i < len(input_lines):
        line = input_lines[i]
        stripped = line.strip()
        
        # Track layer changes
        if ';LAYER_CHANGE' in stripped:
            output_lines.append(line)
            i += 1
            
            # Look for Z height in next few lines
            for j in range(i, min(i + 5, len(input_lines))):
                z_match = re.match(r';Z:([\d.]+)', input_lines[j].strip())
                if z_match:
                    z_height = float(z_match.group(1))
                    tower.reset_for_layer(z_height, config)
                    output_lines.append(f"; [Tower layer {tower.layer_num}, Z={z_height}]\n")
                    
                    # If interlacing, check if we need to switch tools
                    if interlace_active:
                        # Determine correct tool for this layer
                        if tower.layer_num % 2 == 1:
                            needed_tool = config.mix_tool_even
                        else:
                            needed_tool = config.mix_tool_odd
                        
                        if needed_tool != current_tool:
                            do_tool_change(
                                output_lines, tower, config,
                                current_tool, needed_tool, 
                                f"T{needed_tool} (interlace layer {tower.layer_num})"
                            )
                            current_tool = needed_tool
                            tool_change_count += 1
                    break
            continue
        
        # Check for tool commands
        tool_match = tool_pattern.match(stripped)
        if tool_match:
            requested_tool = int(tool_match.group(1))
            
            # Handle T5 (interlacing)
            if requested_tool == config.virtual_tool:
                interlace_active = True
                # Determine tool based on layer number
                if tower.layer_num % 2 == 1:
                    actual_tool = config.mix_tool_even
                else:
                    actual_tool = config.mix_tool_odd
                tool_type = f"T{actual_tool} (T5->interlace)"
            else:
                # Non-T5 tool -> Exit interlace mode
                interlace_active = False
                actual_tool = requested_tool
                tool_type = f"T{actual_tool}"
            
            # For FIRST tool change, let slicer's intro line handle priming
            if tool_change_count == 0:
                output_lines.append(f"\n; ========== FIRST TOOL: T{actual_tool} (slicer intro line will prime) ==========\n")
                output_lines.append(f"T{actual_tool}\n")
                current_tool = actual_tool
                tool_change_count += 1
                
                # Let slicer's intro line pass through, but skip old custom purge code
                i += 1
                while i < len(input_lines):
                    next_line = input_lines[i].strip()
                    
                    # Stop when we hit actual print content
                    if (';TYPE:' in next_line or 
                        '; printing object' in next_line or
                        ';LAYER_CHANGE' in next_line):
                        break
                    
                    # Skip old custom purge code (from previous experiments)
                    if ('move to purge cube' in next_line or 
                        'Minimal toolchange' in next_line or
                        ('G1 E' in next_line and ('small purge' in next_line or 'tiny retract' in next_line)) or
                        ('G1 X5 Y5' in next_line and 'purge' in next_line.lower())):
                        output_lines.append(f"; [SKIPPED OLD PURGE CODE] {next_line}\n")
                        i += 1
                        continue
                    
                    output_lines.append(input_lines[i])
                    i += 1
                
                continue
            
            # For subsequent tool changes, use our tower
            if actual_tool != current_tool:
                do_tool_change(
                    output_lines, tower, config,
                    current_tool, actual_tool, tool_type
                )
                current_tool = actual_tool
                tool_change_count += 1
                
                # Skip slicer's purge code after our tower handles it
                i += 1
                while i < len(input_lines):
                    next_line = input_lines[i].strip()
                    
                    # Stop skipping when we hit actual print content
                    if (';TYPE:' in next_line or 
                        '; printing object' in next_line or
                        ';LAYER_CHANGE' in next_line):
                        break
                    
                    # Keep temperature and LA settings
                    if next_line.startswith(('M104', 'M109', 'M900', 'M221')):
                        output_lines.append(input_lines[i])
                        i += 1
                        continue
                    
                    # Keep progress indicators
                    if next_line.startswith('M73'):
                        output_lines.append(input_lines[i])
                        i += 1
                        continue
                    
                    # Pass through empty lines and comments
                    if next_line == '' or next_line.startswith(';'):
                        output_lines.append(input_lines[i])
                        i += 1
                        continue
                    
                    # Skip G1 moves with E values (slicer's purge)
                    if re.match(r'^G1\s+.*E', next_line):
                        output_lines.append(f"; [SKIPPED SLICER PURGE] {next_line}\n")
                        i += 1
                        continue
                    
                    # Skip G92 E resets
                    if next_line.startswith('G92 E'):
                        output_lines.append(f"; [SKIPPED] {next_line}\n")
                        i += 1
                        continue
                    
                    # Skip Z moves that are part of purge sequence
                    if re.match(r'^G1\s+Z', next_line):
                        output_lines.append(f"; [SKIPPED] {next_line}\n")
                        i += 1
                        continue
                    
                    # Keep pure travel moves
                    if re.match(r'^G1\s+[XY]', next_line) and 'E' not in next_line:
                        output_lines.append(input_lines[i])
                        i += 1
                        continue
                    
                    # Stop on anything else
                    break
            else:
                output_lines.append(f"; [SKIPPED - T{actual_tool} already loaded]\n")
                i += 1
            
            continue
        
        # Skip old custom purge code that appears before T commands
        if 'move to purge cube' in stripped or 'Minimal toolchange' in stripped:
            output_lines.append(f"; [SKIPPED OLD PURGE CODE] {stripped}\n")
            i += 1
            continue
        
        if stripped.startswith('G1 E') and ('small purge' in stripped or 'tiny retract' in stripped):
            output_lines.append(f"; [SKIPPED OLD PURGE CODE] {stripped}\n")
            i += 1
            continue
        
        if 'G1 X5 Y5' in stripped and 'purge' in stripped.lower():
            output_lines.append(f"; [SKIPPED OLD PURGE CODE] {stripped}\n")
            i += 1
            continue
        
        # Not a tool change - pass through normally
        output_lines.append(line)
        i += 1
    
    # Print statistics
    print(f"\n=== LayerWeave Statistics ===")
    print(f"Total tool changes processed: {tool_change_count}")
    print(f"Interlace mode at end: {'active' if interlace_active else 'inactive'}")
    print(f"Tower location: X{config.tower_x1}-{config.tower_x2}, Y{config.tower_y1}-{config.tower_y2}")
    print(f"Purge per change: {config.purge_length}mm")
    print(f"Prime per change: {config.prime_length}mm")
    print()
    
    return output_lines


def add_header(lines: List[str], config: Config) -> List[str]:
    """Add header comments to processed G-code."""
    header = [
        "; =====================================================\n",
        "; Processed by LayerWeave\n", 
        "; https://github.com/obregoru/LayerWeave\n",
        "; =====================================================\n",
        f"; T{config.virtual_tool} -> alternating T{config.mix_tool_even}/T{config.mix_tool_odd}\n",
        f"; Wipe Tower: X{config.tower_x1}-{config.tower_x2}, Y{config.tower_y1}-{config.tower_y2}\n",
        f"; Purge: {config.purge_length}mm, Prime: {config.prime_length}mm\n",
        "; =====================================================\n\n",
    ]
    
    # Find first G-code command and insert header before it
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(('G', 'M', 'T')) and not stripped.startswith(';'):
            return lines[:i] + header + lines[i:]
    
    return header + lines


# =============================================================================
# MAIN
# =============================================================================

def main():
    if len(sys.argv) < 2:
        print("LayerWeave - MMU3 Interlace Post-Processor")
        print()
        print(f"Usage: {sys.argv[0]} input.gcode [output.gcode]")
        print()
        print("Creates a wipe tower for all tool changes and replaces")
        print("T5 with alternating T0/T1 for vertical color interlacing.")
        print()
        print("See README.md for PrusaSlicer configuration.")
        sys.exit(1)
    
    input_file = sys.argv[1]
    
    if len(sys.argv) >= 3:
        output_file = sys.argv[2]
    else:
        base, ext = os.path.splitext(input_file)
        output_file = f"{base}_interlaced{ext}"
    
    if not os.path.exists(input_file):
        print(f"Error: Input file '{input_file}' not found.")
        sys.exit(1)
    
    config = Config()
    
    print(f"Reading: {input_file}")
    
    with open(input_file, 'r', encoding='utf-8') as f:
        input_lines = f.readlines()
    
    print(f"Processing {len(input_lines)} lines...")
    
    output_lines = process_gcode(input_lines, config)
    output_lines = add_header(output_lines, config)
    
    with open(output_file, 'w', encoding='utf-8') as f:
        f.writelines(output_lines)
    
    print(f"Output written to: {output_file}")
    
    # Verify no T5 remaining
    t5_remaining = sum(1 for line in output_lines if re.match(r'^T5\s*$', line.strip()))
    if t5_remaining > 0:
        print(f"WARNING: {t5_remaining} T5 commands still remain!")
    else:
        print("✓ All T5 commands replaced.")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
corrupt.py — Stylistic Image Corrupter
Interactive TUI powered by rich + questionary
"""

import os
import sys
import time
from pathlib import Path

import questionary
from questionary import Style
from rich import box
from rich.align import Align
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn
from rich.table import Table
from rich.text import Text

from effects import (
    EFFECT_FN,
    PRESETS,
    apply_preset,
    channel_shift,
    databend,
    glitch_blocks,
    pixel_sort,
    vhs,
    wave_warp,
)
from PIL import Image

console = Console()

BANNER = """
 ██████╗ ██████╗ ██████╗ ██████╗ ██╗   ██╗██████╗ ████████╗
██╔════╝██╔═══██╗██╔══██╗██╔══██╗██║   ██║██╔══██╗╚══██╔══╝
██║     ██║   ██║██████╔╝██████╔╝██║   ██║██████╔╝   ██║
██║     ██║   ██║██╔══██╗██╔══██╗██║   ██║██╔═══╝    ██║
╚██████╗╚██████╔╝██║  ██║██║  ██║╚██████╔╝██║        ██║
 ╚═════╝ ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═╝ ╚═════╝ ╚═╝        ╚═╝
"""

GLITCH_STYLE = Style([
    ("qmark",     "fg:#ff79c6 bold"),
    ("question",  "fg:#f8f8f2 bold"),
    ("answer",    "fg:#50fa7b bold"),
    ("pointer",   "fg:#ff79c6 bold"),
    ("highlighted","fg:#bd93f9 bold"),
    ("selected",  "fg:#50fa7b"),
    ("separator", "fg:#6272a4"),
    ("instruction","fg:#6272a4"),
])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def print_banner():
    console.print(Text(BANNER, style="bold magenta"), justify="center")
    console.print(
        Align.center(
            Text("✦  stylistic image corruption engine  ✦", style="dim cyan")
        )
    )
    console.rule(style="dim magenta")


def prompt_image_path() -> Path:
    while True:
        answer = questionary.path(
            "Input image path:",
            style=GLITCH_STYLE,
        ).ask()
        if answer is None:
            console.print("[red]Cancelled.[/red]")
            sys.exit(0)
        p = Path(answer).expanduser().resolve()
        if p.is_file():
            try:
                img = Image.open(p)
                img.verify()
                console.print(f"  [green]✓[/green] Loaded [bold]{p.name}[/bold]")
                return p
            except Exception as e:
                console.print(f"  [red]✗ Not a valid image:[/red] {e}")
        else:
            console.print(f"  [red]✗ File not found:[/red] {p}")


def prompt_output_path(input_path: Path) -> Path:
    stem = input_path.stem
    suffix = input_path.suffix or ".png"
    default_name = f"{stem}_corrupted{suffix}"
    default_path = str(input_path.parent / default_name)

    answer = questionary.path(
        "Output path:",
        default=default_path,
        style=GLITCH_STYLE,
    ).ask()
    if answer is None:
        sys.exit(0)
    return Path(answer).expanduser().resolve()


def show_image_info(img: Image.Image, path: Path):
    t = Table(box=box.SIMPLE, show_header=False, padding=(0, 2))
    t.add_column("key",   style="dim cyan",  no_wrap=True)
    t.add_column("value", style="bold white", no_wrap=True)
    t.add_row("File",   path.name)
    t.add_row("Size",   f"{img.width} × {img.height} px")
    t.add_row("Mode",   img.mode)
    t.add_row("Format", str(img.format or "—"))
    console.print(Panel(t, title="[bold cyan]Image Info[/bold cyan]",
                        border_style="dim cyan", padding=(0, 1)))


# ---------------------------------------------------------------------------
# Preset flow
# ---------------------------------------------------------------------------

def run_preset_flow(img: Image.Image) -> Image.Image:
    choices = []
    for name, meta in PRESETS.items():
        choices.append(questionary.Choice(
            title=f"{name:<18}  {meta['description']}",
            value=name,
        ))

    answer = questionary.select(
        "Choose a preset:",
        choices=choices,
        style=GLITCH_STYLE,
    ).ask()
    if answer is None:
        sys.exit(0)

    with Progress(
        SpinnerColumn(style="magenta"),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(bar_width=30, style="magenta", complete_style="bold green"),
        console=console,
        transient=True,
    ) as progress:
        steps = PRESETS[answer]["steps"]
        task = progress.add_task(f"Applying [bold]{answer}[/bold]…", total=len(steps))
        for effect_name, kwargs in steps:
            progress.update(task, description=f"  [cyan]{effect_name}[/cyan]…")
            img = EFFECT_FN[effect_name](img, **kwargs)
            progress.advance(task)

    console.print(f"  [green]✓[/green] Preset [bold]{answer}[/bold] applied.")
    return img


# ---------------------------------------------------------------------------
# Custom effect builder
# ---------------------------------------------------------------------------

EFFECT_PARAMS = {
    "pixel_sort": [
        ("direction",  "horizontal or vertical",       "horizontal"),
        ("mode",       "brightness/hue/saturation/red/green/blue", "brightness"),
        ("threshold",  "sort threshold 0.0–1.0",        "0.25"),
        ("reverse",    "reverse sort? (true/false)",    "false"),
    ],
    "channel_shift": [
        ("r_x",  "red channel X offset (px)",   "8"),
        ("r_y",  "red channel Y offset (px)",   "0"),
        ("g_x",  "green channel X offset (px)", "0"),
        ("g_y",  "green channel Y offset (px)", "0"),
        ("b_x",  "blue channel X offset (px)",  "-8"),
        ("b_y",  "blue channel Y offset (px)",  "0"),
    ],
    "glitch_blocks": [
        ("intensity",    "fraction of rows glitched 0.0–1.0", "0.5"),
        ("block_height", "max slice height (px)",              "12"),
        ("max_shift",    "max horizontal shift (px)",          "80"),
        ("num_passes",   "number of glitch passes",            "3"),
    ],
    "databend": [
        ("intensity",   "corruption fraction 0.0–1.0", "0.3"),
        ("chunk_size",  "bytes per corruption burst",  "512"),
        ("xor_mask",    "XOR mask (0 = random bytes)", "0"),
    ],
    "vhs": [
        ("scanline_opacity",     "scanline darkness 0.0–1.0",  "0.35"),
        ("bleed_strength",       "chroma bleed 0.0–1.0",       "0.6"),
        ("noise_amount",         "noise intensity 0.0–1.0",    "0.05"),
        ("chroma_bleed",         "chroma blur kernel size",     "6"),
        ("head_switching_lines", "bottom glitch line count",    "4"),
    ],
    "wave_warp": [
        ("h_amplitude",  "horizontal wave amplitude (px)", "10"),
        ("h_frequency",  "horizontal wave frequency",      "0.05"),
        ("v_amplitude",  "vertical wave amplitude (px)",   "10"),
        ("v_frequency",  "vertical wave frequency",        "0.05"),
        ("phase_h",      "horizontal phase (0–6.28)",      "0.0"),
        ("phase_v",      "vertical phase (0–6.28)",        "0.0"),
    ],
}

EFFECT_LABELS = {
    "pixel_sort":    "Pixel Sort        — sort pixels by brightness/hue/saturation",
    "channel_shift": "Channel Shift     — chromatic aberration via RGB displacement",
    "glitch_blocks": "Glitch Blocks     — horizontal slice displacement",
    "databend":      "Databend          — raw byte corruption",
    "vhs":           "VHS               — tape artifacts, scanlines, chroma bleed",
    "wave_warp":     "Wave Warp         — sine-wave spatial distortion",
}


def parse_param(value: str, param_name: str):
    """Coerce a string parameter to the right Python type."""
    if value.lower() in ("true", "yes", "1"):
        return True
    if value.lower() in ("false", "no", "0"):
        return False
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        pass
    return value  # keep as string


def prompt_effect_params(effect_name: str) -> dict:
    params = EFFECT_PARAMS[effect_name]
    console.print(f"\n  [bold cyan]{effect_name}[/bold cyan] parameters:\n")
    kwargs = {}
    for param_name, description, default in params:
        answer = questionary.text(
            f"  {param_name} ({description})",
            default=default,
            style=GLITCH_STYLE,
        ).ask()
        if answer is None:
            sys.exit(0)
        kwargs[param_name] = parse_param(answer.strip(), param_name)
    return kwargs


def run_custom_flow(img: Image.Image) -> Image.Image:
    """Let the user stack multiple effects manually."""
    applied = []

    while True:
        console.rule(style="dim magenta")

        # Show applied effects so far
        if applied:
            t = Table(box=box.SIMPLE, show_header=False)
            t.add_column("#",      style="dim", width=3)
            t.add_column("Effect", style="bold cyan")
            for i, (name, _) in enumerate(applied, 1):
                t.add_row(str(i), name)
            console.print(Panel(t, title="[bold]Applied Effects[/bold]",
                                border_style="dim green", padding=(0, 1)))

        choices = [questionary.Choice(title=label, value=key)
                   for key, label in EFFECT_LABELS.items()]
        choices.append(questionary.Choice(title="─── Done — apply all effects ───", value="__done__"))

        answer = questionary.select(
            "Add an effect:",
            choices=choices,
            style=GLITCH_STYLE,
        ).ask()

        if answer is None or answer == "__done__":
            break

        kwargs = prompt_effect_params(answer)
        applied.append((answer, kwargs))

    if not applied:
        console.print("  [yellow]No effects selected; returning original image.[/yellow]")
        return img

    with Progress(
        SpinnerColumn(style="magenta"),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(bar_width=30, style="magenta", complete_style="bold green"),
        console=console,
        transient=True,
    ) as progress:
        task = progress.add_task("Applying effects…", total=len(applied))
        for effect_name, kwargs in applied:
            progress.update(task, description=f"  [cyan]{effect_name}[/cyan]…")
            img = EFFECT_FN[effect_name](img, **kwargs)
            progress.advance(task)

    console.print(f"  [green]✓[/green] {len(applied)} effect(s) applied.")
    return img


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

def main():
    print_banner()

    while True:
        # 1. Load image
        console.print()
        input_path = prompt_image_path()
        img = Image.open(input_path).convert("RGB")
        show_image_info(img, input_path)

        # 2. Preset or custom
        mode = questionary.select(
            "How do you want to corrupt the image?",
            choices=[
                questionary.Choice("Preset  — pick a curated glitch recipe",    value="preset"),
                questionary.Choice("Custom  — build your own effect chain",      value="custom"),
            ],
            style=GLITCH_STYLE,
        ).ask()
        if mode is None:
            sys.exit(0)

        # 3. Apply effects
        if mode == "preset":
            result = run_preset_flow(img)
        else:
            result = run_custom_flow(img)

        # 4. Save
        output_path = prompt_output_path(input_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fmt = output_path.suffix.lstrip(".").upper()
        if fmt not in ("PNG", "JPEG", "JPG", "BMP", "TIFF", "WEBP"):
            fmt = "PNG"
            if not output_path.suffix:
                output_path = output_path.with_suffix(".png")

        save_kwargs = {}
        if fmt in ("JPEG", "JPG"):
            save_kwargs["quality"] = 95
            save_kwargs["subsampling"] = 0

        result.save(str(output_path), format="PNG" if fmt == "PNG" else fmt,
                    **save_kwargs)

        console.print(
            Panel(
                f"[bold green]Saved:[/bold green]  {output_path}\n"
                f"[dim]Size:[/dim]    {result.width} × {result.height} px",
                title="[bold green]✦ Done ✦[/bold green]",
                border_style="green",
                padding=(0, 2),
            )
        )

        # 5. Another round?
        again = questionary.confirm(
            "Corrupt another image?",
            default=True,
            style=GLITCH_STYLE,
        ).ask()
        if not again:
            break

    console.print("\n  [dim magenta]Glitch art awaits. Goodbye.[/dim magenta]\n")


if __name__ == "__main__":
    main()

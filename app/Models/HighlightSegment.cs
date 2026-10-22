namespace Engram.App.Models;

/// <summary>A piece of rendered episode text. `IsHit` marks the exact quote
/// returned by the Core; the renderer never changes the text itself.</summary>
public sealed record HighlightSegment(string Text, bool IsHit);

namespace Engram.App.ViewModels;

/// <summary>A filter choice shared by the memory and sleep workbenches.</summary>
public sealed record FilterOption(string Value, string Label)
{
    public override string ToString() => Label;
}

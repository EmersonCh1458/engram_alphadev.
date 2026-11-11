using System.Collections.ObjectModel;
using System.Text.Json;
using Avalonia.Media;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

/// <summary>Row / side / evidence view models for the sleep page.</summary>
public sealed partial class ProposalRow : ObservableObject
{
    public ProposalRow(
        string id,
        string kind,
        string kindLabel,
        string subject,
        string age,
        string status,
        string reviewText,
        bool isDraft,
        IBrush kindBrush,
        string decisionMeta = "")
    {
        Id = id;
        Kind = kind;
        KindLabel = kindLabel;
        Subject = subject;
        Age = age;
        Status = status;
        ReviewText = reviewText;
        IsDraft = isDraft;
        KindBrush = kindBrush;
        DecisionMeta = decisionMeta;
    }

    public string Id { get; }
    public string Kind { get; }
    public string KindLabel { get; }
    public string Subject { get; }
    public string Age { get; }
    public string Status { get; }
    public string ReviewText { get; }
    public bool IsDraft { get; }
    public IBrush KindBrush { get; }
    public string DecisionMeta { get; }

    [ObservableProperty] private bool _isChecked;

    // 裁决签名时刻的两个可动画量（DESIGN §8）：行左移 8px、淡出。视图模板把
    // 它们绑到 TranslateTransform.X 和 Opacity 上，由视图模型逐帧推进——XAML
    // 里不许出现时长，动画的节拍只能有一个来源。
    [ObservableProperty] private double _exitOffset;
    [ObservableProperty] private double _exitOpacity = 1;

    public event Action<ProposalRow>? CheckedChanged;

    partial void OnIsCheckedChanged(bool value) => CheckedChanged?.Invoke(this);

    public override string ToString() => $"{KindLabel} · {Subject}";
}

public sealed record ReviewRow(
    string Rule,
    string Label,
    string Detail,
    bool Passed,
    string ResultText,
    IBrush Brush,
    bool HasDetail);

public sealed record ProposalEvidenceVm(
    string NodeId,
    string NodeShort,
    string EpisodeId,
    string ShortSrc,
    string Quote,
    string SideLabel)
{
    public bool HasQuote => !string.IsNullOrWhiteSpace(Quote);
}

public sealed class ProposalSideVm
{
    public ProposalSideVm(string nodeId, string label, string objectText, string updatedText, IBrush tone)
    {
        NodeId = nodeId;
        NodeShort = Display.ShortId(nodeId, 16);
        Label = label;
        ObjectText = objectText;
        UpdatedText = updatedText;
        Tone = tone;
    }

    public string NodeId { get; }
    public string NodeShort { get; }
    public string Label { get; }
    public string ObjectText { get; }
    public string UpdatedText { get; }
    public IBrush Tone { get; }
    public ObservableCollection<ProposalEvidenceVm> Evidence { get; } = [];
}

public sealed record FieldRow(string Label, string Value);

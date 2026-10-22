using System.ComponentModel;
using System.Collections.ObjectModel;
using System.Text.Json;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

/// <summary>One side-by-side line of the managed block that would be written.</summary>
public sealed record PersonaDiffRow(string Left, string Right, bool LeftChanged, bool RightChanged);

public sealed record PersonaVersionRow(string Version, string Reason, string Hash, string Created);

/// <summary>
/// Persona authoring on the desktop: create a draft, edit the thin fields, the
/// user activates it, publishing to a host file stays a separate confirmed step.
/// Every rule (validation, one persona per host, draft never renders) lives in
/// the Python core; this page only drives it and shows the result.
/// </summary>
public partial class PersonaViewModel : ObservableObject, IPage
{
    private readonly IStatusSink? _statusSink;
    private CoreClient? _client;

    public PersonaViewModel(INavigator? navigator = null, IStatusSink? statusSink = null)
    {
        _statusSink = statusSink;
        PropertyChanged += OnFieldChanged;
    }

    public ObservableCollection<string> Hosts { get; } = [];
    public ObservableCollection<PersonaVersionRow> Versions { get; } = [];
    public ObservableCollection<PersonaDiffRow> DiffRows { get; } = [];

    public string? PersonaId { get; private set; }

    [ObservableProperty] private string _selectedHost = "";
    [ObservableProperty] private string _name = "";
    [ObservableProperty] private string _role = "";
    [ObservableProperty] private string _tone = "direct";
    [ObservableProperty] private string _language = "zh";
    [ObservableProperty] private string _verbosity = "concise";
    [ObservableProperty] private string _autonomy = "confirm";
    [ObservableProperty] private string _verification = "verify";
    [ObservableProperty] private bool _planFirst;
    [ObservableProperty] private string _valuesText = "";
    [ObservableProperty] private string _boundariesText = "";
    [ObservableProperty] private string _renderedText = "";
    [ObservableProperty] private string _previewText = "";
    [ObservableProperty] private string _statusText = "";
    [ObservableProperty] private string _versionText = "—";
    [ObservableProperty] private string _stateNote = "";
    [ObservableProperty] private string _error = "";
    [ObservableProperty] private bool _hasError;
    [ObservableProperty] private bool _isBusy;
    [ObservableProperty] private bool _hasPersona;
    [ObservableProperty] private bool _isDraft;
    [ObservableProperty] private bool _isLive;
    [ObservableProperty] private bool _isRetired;
    [ObservableProperty] private string _publishTarget = "";
    [ObservableProperty] private string _publishMeta = "";
    [ObservableProperty] private bool _hasPublishPlan;
    [ObservableProperty] private bool _publishChanged;

    public bool NeedsCreate => !HasPersona;
    public bool CanActivate => IsDraft;
    public bool CanRetire => IsLive;
    public bool CanRestore => IsRetired;
    public bool HasVersions => Versions.Count > 0;
    public bool HasDiff => DiffRows.Count > 0;
    public bool HasStateNote => !string.IsNullOrWhiteSpace(StateNote);

    /// <summary>
    /// What the render pane shows. A blank pane looked like a bug; the reason a
    /// draft has nothing to render is exactly the thing worth saying.
    /// </summary>
    public string RenderedDisplay => !string.IsNullOrWhiteSpace(PreviewText)
        ? PreviewText
        : !string.IsNullOrWhiteSpace(RenderedText)
        ? RenderedText
        : IsDraft
            ? "草稿尚未启用——点「启用（进入注入）」后，这里会显示该宿主每一轮收到的原文。"
            : IsRetired
                ? "已停用——不进入注入。需要时点「恢复为草稿」再启用。"
                : "这个宿主还没有生效的人格。先在左侧新建草稿并启用。";

    partial void OnRenderedTextChanged(string value) => OnPropertyChanged(nameof(RenderedDisplay));

    partial void OnPreviewTextChanged(string value)
    {
        OnPropertyChanged(nameof(RenderedDisplay));
        OnPropertyChanged(nameof(IsPreviewing));
    }

    /// <summary>True while the pane shows an unsaved body (live preview).</summary>
    public bool IsPreviewing => !string.IsNullOrWhiteSpace(PreviewText);

    private static readonly HashSet<string> PreviewFields =
    [
        nameof(Name), nameof(Role), nameof(Tone), nameof(Language), nameof(Verbosity),
        nameof(Autonomy), nameof(Verification), nameof(PlanFirst),
        nameof(ValuesText), nameof(BoundariesText),
    ];

    private CancellationTokenSource? _previewCts;

    private void OnFieldChanged(object? sender, PropertyChangedEventArgs args)
    {
        if (args.PropertyName is null || !PreviewFields.Contains(args.PropertyName)) return;
        SchedulePreview();
    }

    /// <summary>
    /// Ask Core to render the current form, 250 ms after the last keystroke. The
    /// renderer has exactly one owner (Core), so the preview here is the same
    /// text a host would receive — not a look-alike the client draws itself.
    /// </summary>
    private void SchedulePreview()
    {
        if (_client is null || !HasPersona) return;
        _previewCts?.Cancel();
        var cts = new CancellationTokenSource();
        _previewCts = cts;
        _ = PreviewAsync(cts);
    }

    private async Task PreviewAsync(CancellationTokenSource cts)
    {
        try
        {
            await Task.Delay(250, cts.Token);
            if (_client is null || !HasPersona) return;
            var result = await _client.PreviewPersonaAsync(SelectedHost, BuildBody());
            if (cts.IsCancellationRequested) return;
            PreviewText = result.Text;
        }
        catch (OperationCanceledException)
        {
            // A newer keystroke superseded this preview.
        }
        catch
        {
            // Preview is advisory: never surface it as a page error.
        }
    }
    partial void OnErrorChanged(string value) => HasError = !string.IsNullOrWhiteSpace(value);
    partial void OnStateNoteChanged(string value) => OnPropertyChanged(nameof(HasStateNote));
    partial void OnHasPersonaChanged(bool value) => OnPropertyChanged(nameof(NeedsCreate));
    partial void OnIsDraftChanged(bool value)
    {
        OnPropertyChanged(nameof(CanActivate));
        OnPropertyChanged(nameof(RenderedDisplay));
    }
    partial void OnIsLiveChanged(bool value) => OnPropertyChanged(nameof(CanRetire));
    partial void OnIsRetiredChanged(bool value)
    {
        OnPropertyChanged(nameof(CanRestore));
        OnPropertyChanged(nameof(RenderedDisplay));
    }

    public void Attach(CoreClient client) => _client = client;

    public async Task FocusAsync(string? id) => await RefreshAsync();

    public async Task RefreshAsync()
    {
        if (_client is null) return;
        IsBusy = true;
        try
        {
            var data = await _client.GetPersonaAsync();
            Apply(data);
            Error = "";
        }
        catch (Exception ex)
        {
            Error = "读取人格失败：" + ex.Message;
        }
        finally
        {
            IsBusy = false;
        }
    }

    /// <summary>Pure state application: the whole page can be tested without HTTP.</summary>
    public void Apply(PersonaListDto data)
    {
        PreviewText = "";
        if (data.Hosts is { Count: > 0 })
        {
            Hosts.Clear();
            foreach (var host in data.Hosts) Hosts.Add(host);
        }

        var row = data.Personas.FirstOrDefault();
        Versions.Clear();
        DiffRows.Clear();
        HasPublishPlan = false;
        PublishMeta = "";

        if (row is null)
        {
            PersonaId = null;
            HasPersona = false;
            IsDraft = false;
            IsLive = false;
            IsRetired = false;
            StatusText = "还没有人格";
            VersionText = "—";
            RenderedText = "";
            StateNote = "一个宿主只有一份人格；新建先落草稿，启用后才进入注入。";
            if (string.IsNullOrWhiteSpace(SelectedHost)) SelectedHost = Hosts.FirstOrDefault() ?? "";
            return;
        }

        PersonaId = row.Id;
        HasPersona = true;
        if (!string.IsNullOrWhiteSpace(row.Host)) SelectedHost = row.Host!;
        StatusText = string.IsNullOrWhiteSpace(row.Status) ? "未知状态" : row.Status!;
        IsDraft = row.Status == "draft";
        IsLive = row.Status == "active";
        IsRetired = row.Status is "deprecated" or "expired";
        RenderedText = row.Rendered ?? "";
        VersionText = row.Version is int currentVersion
            ? "v" + currentVersion
            : row.Versions is { Count: > 0 } ? "v" + row.Versions[^1].Version : "—";
        StateNote = row.Error ?? (IsDraft
            ? "草稿：还没有进入任何宿主的注入。确认内容后点「启用」。"
            : IsLive ? "生效中：这块身份文案会进入该宿主的每一轮 prompt。" : "");
        LoadBody(row.Body);
        foreach (var version in row.Versions ?? [])
            Versions.Add(new PersonaVersionRow(
                "v" + version.Version,
                VersionReason(version.Reason),
                Short(version.Hash),
                ShortStamp(version.CreatedAt)));
        OnPropertyChanged(nameof(HasVersions));
    }

    private static string VersionReason(string? reason) => reason switch
    {
        null or "" => "更新",
        "create" => "创建",
        "create-draft" => "创建草稿",
        "activate" => "启用",
        "update" => "保存",
        _ => reason!,
    };

    private static string Short(string? value) =>
        string.IsNullOrEmpty(value) ? "—" : value.Length <= 10 ? value : value[..10];

    private static string ShortStamp(string? iso) =>
        DateTime.TryParse(iso, out var stamp) ? stamp.ToLocalTime().ToString("MM-dd HH:mm") : "—";

    private void LoadBody(JsonElement? body)
    {
        if (body is not { ValueKind: JsonValueKind.Object } root) return;
        if (root.TryGetProperty("identity", out var identity))
        {
            Name = Text(identity, "name");
            Role = Text(identity, "role");
        }
        if (root.TryGetProperty("voice", out var voice))
        {
            Tone = Fallback(Text(voice, "tone"), "direct");
            Language = Fallback(Text(voice, "language"), "zh");
            Verbosity = Fallback(Text(voice, "verbosity"), "concise");
        }
        if (root.TryGetProperty("working_style", out var style))
        {
            Autonomy = Fallback(Text(style, "autonomy"), "confirm");
            Verification = Fallback(Text(style, "verification"), "verify");
            PlanFirst = style.TryGetProperty("plan_first", out var plan) && plan.ValueKind == JsonValueKind.True;
        }
        ValuesText = ListText(root, "values");
        BoundariesText = ListText(root, "boundaries");
    }

    private static string Text(JsonElement element, string key) =>
        element.ValueKind == JsonValueKind.Object && element.TryGetProperty(key, out var value)
            && value.ValueKind == JsonValueKind.String
            ? value.GetString() ?? ""
            : "";

    private static string Fallback(string value, string fallback) =>
        string.IsNullOrWhiteSpace(value) ? fallback : value;

    private static string ListText(JsonElement root, string key)
    {
        if (!root.TryGetProperty(key, out var value) || value.ValueKind != JsonValueKind.Array) return "";
        return string.Join("\n", value.EnumerateArray()
            .Where(item => item.ValueKind == JsonValueKind.String)
            .Select(item => item.GetString() ?? "")
            .Where(text => text.Length > 0));
    }

    /// <summary>The thin persona fields; the core's normalizer fills anything else.</summary>
    public Dictionary<string, object?> BuildBody() => new()
    {
        ["identity"] = new Dictionary<string, object?>
        {
            ["name"] = Name.Trim(),
            ["role"] = Role.Trim(),
        },
        ["voice"] = new Dictionary<string, object?>
        {
            ["tone"] = Tone.Trim(),
            ["language"] = Language.Trim(),
            ["verbosity"] = Verbosity.Trim(),
        },
        ["working_style"] = new Dictionary<string, object?>
        {
            ["autonomy"] = Autonomy.Trim(),
            ["verification"] = Verification.Trim(),
            ["plan_first"] = PlanFirst,
        },
        ["values"] = SplitLines(ValuesText),
        ["boundaries"] = SplitLines(BoundariesText),
    };

    private static List<string> SplitLines(string text) =>
        text.Replace("\r\n", "\n").Split('\n')
            .Select(line => line.Trim())
            .Where(line => line.Length > 0)
            .ToList();

    [RelayCommand]
    public async Task CreateAsync()
    {
        if (_client is null) return;
        if (string.IsNullOrWhiteSpace(Name)) { Error = "先填名字"; return; }
        if (string.IsNullOrWhiteSpace(SelectedHost)) { Error = "先选一个宿主"; return; }
        IsBusy = true;
        try
        {
            var result = await _client.CreatePersonaAsync(SelectedHost, Name.Trim(), Role.Trim());
            _statusSink?.SetStatus($"已建草稿 {result.Id}（启用后才注入）");
            await RefreshAsync();
        }
        catch (Exception ex) { Error = "新建失败：" + ex.Message; }
        finally { IsBusy = false; }
    }

    [RelayCommand]
    public async Task SaveAsync()
    {
        if (_client is null || !HasPersona) return;
        if (string.IsNullOrWhiteSpace(Name)) { Error = "名字不能为空"; return; }
        IsBusy = true;
        try
        {
            var result = await _client.SavePersonaAsync(SelectedHost, BuildBody());
            PreviewText = "";
            _statusSink?.SetStatus($"已保存，新版本 v{result.Version}");
            await RefreshAsync();
        }
        catch (Exception ex) { Error = "保存失败：" + ex.Message; }
        finally { IsBusy = false; }
    }

    [RelayCommand]
    public async Task ActivateAsync()
    {
        if (_client is null || !HasPersona) return;
        IsBusy = true;
        try
        {
            var result = await _client.ActivatePersonaAsync(SelectedHost);
            _statusSink?.SetStatus($"{SelectedHost} 的人格已启用（v{result.Version}）");
            await RefreshAsync();
        }
        catch (Exception ex) { Error = "启用失败：" + ex.Message; }
        finally { IsBusy = false; }
    }

    [RelayCommand]
    public async Task RetireAsync()
    {
        if (_client is null || !HasPersona) return;
        IsBusy = true;
        try
        {
            var result = await _client.RetirePersonaAsync(SelectedHost);
            _statusSink?.SetStatus($"{SelectedHost} 的人格已停用（v{result.Version}），版本与哈希保留");
            await RefreshAsync();
        }
        catch (Exception ex) { Error = "停用失败：" + ex.Message; }
        finally { IsBusy = false; }
    }

    [RelayCommand]
    public async Task RestoreAsync()
    {
        if (_client is null || !HasPersona) return;
        IsBusy = true;
        try
        {
            var result = await _client.RestorePersonaAsync(SelectedHost);
            _statusSink?.SetStatus($"已恢复为草稿（v{result.Version}），确认后启用");
            await RefreshAsync();
        }
        catch (Exception ex) { Error = "恢复失败：" + ex.Message; }
        finally { IsBusy = false; }
    }

    [RelayCommand]
    public async Task PlanPublishAsync()
    {
        if (_client is null || !HasPersona || !IsLive) return;
        IsBusy = true;
        try
        {
            var plan = await _client.GetPublishPlanAsync(SelectedHost, PublishTarget);
            ApplyPublishPlan(plan);
            Error = "";
        }
        catch (Exception ex) { Error = "读取发布计划失败：" + ex.Message; }
        finally { IsBusy = false; }
    }

    /// <summary>Pure: also what the headless tests drive.</summary>
    public void ApplyPublishPlan(PublishPlanEnvelope plan)
    {
        HasPublishPlan = true;
        PublishChanged = plan.Plan.Changed;
        PublishMeta = plan.Plan.Changed
            ? $"{plan.Plan.Target} · v{plan.Plan.Version} {plan.Plan.Mode} · 会写盘"
            : $"{plan.Plan.Target} · v{plan.Plan.Version} {plan.Plan.Mode} · 已是最新（不写盘）";
        DiffRows.Clear();
        foreach (var row in BuildDiff(plan.Before, plan.After)) DiffRows.Add(row);
        OnPropertyChanged(nameof(HasDiff));
    }

    [RelayCommand]
    public async Task ApplyPublishAsync()
    {
        if (_client is null || !HasPublishPlan || !PublishChanged) return;
        IsBusy = true;
        try
        {
            var result = await _client.ApplyPublishAsync(SelectedHost, PublishTarget);
            _statusSink?.SetStatus($"已发布 v{result.Plan.Version}（块 {Short(result.Plan.BlockHash)}）");
            var plan = await _client.GetPublishPlanAsync(SelectedHost, PublishTarget);
            ApplyPublishPlan(plan);
        }
        catch (Exception ex) { Error = "发布失败：" + ex.Message; }
        finally { IsBusy = false; }
    }

    /// <summary>
    /// Side-by-side of the changed region: common prefix/suffix are trimmed, the
    /// middle is paired line by line. A managed block is small enough that this
    /// is both cheap and honest about which lines appear or disappear.
    /// </summary>
    public static IReadOnlyList<PersonaDiffRow> BuildDiff(string before, string after)
    {
        var left = before.Replace("\r\n", "\n").Split('\n');
        var right = after.Replace("\r\n", "\n").Split('\n');
        var head = 0;
        while (head < left.Length && head < right.Length && left[head] == right[head]) head++;
        var tail = 0;
        while (tail < left.Length - head && tail < right.Length - head
               && left[^(tail + 1)] == right[^(tail + 1)]) tail++;

        var rows = new List<PersonaDiffRow>();
        var leftEnd = left.Length - tail;
        var rightEnd = right.Length - tail;
        for (var index = head; index < leftEnd || index < rightEnd; index++)
        {
            var leftText = index < leftEnd && index < left.Length ? left[index] : null;
            var rightText = index < rightEnd && index < right.Length ? right[index] : null;
            if (leftText == rightText)
            {
                rows.Add(new PersonaDiffRow(leftText ?? "", rightText ?? "", false, false));
                continue;
            }
            rows.Add(new PersonaDiffRow(leftText ?? "", rightText ?? "", leftText is not null, rightText is not null));
        }
        return rows;
    }
}

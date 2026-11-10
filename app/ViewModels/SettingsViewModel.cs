using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

public sealed record SettingsOption(string Value, string Label)
{
    public override string ToString() => Label;
}

/// <summary>
/// Preferences with an explicit save. The previous version auto-saved on every
/// keystroke and rebuilt the payload from scratch, which silently overwrote
/// publish.default_target and advanced.read_only. This version round-trips the
/// loaded document and only writes the fields the page actually owns.
/// </summary>
public partial class SettingsViewModel : ObservableObject, IPage
{
    private static readonly HashSet<string> FormProperties =
    [
        nameof(RecallBudgetText),
        nameof(RecallLimitText),
        nameof(CaptureEnabled),
        nameof(HookEnabled),
        nameof(SleepBudgetText),
        nameof(SelectedSchedule),
        nameof(SelectedMotion),
        nameof(SelectedTheme),
    ];

    private ICoreClient? _client;
    private SettingsDto? _loaded;
    private bool _loading;

    public SettingsViewModel(IStatusSink? statusSink = null)
    {
        _statusSink = statusSink;
        _loading = true;
        SelectedSchedule = Schedules[0];
        SelectedMotion = Motions[0];
        SelectedTheme = Themes[0];
        _loading = false;
        PropertyChanged += OnPropertyChanged;
    }

    private readonly IStatusSink? _statusSink;

    public List<SettingsOption> Schedules { get; } =
    [
        new("manual", "手动"),
        new("daily", "每日"),
        new("weekly", "每周"),
    ];

    public List<SettingsOption> Motions { get; } =
    [
        new("full", "完整"),
        new("reduced", "减少"),
    ];

    public List<SettingsOption> Themes { get; } =
    [
        new("dark", "深色 Nocturne"),
        new("light", "浅色 Daylight"),
    ];

    [ObservableProperty] private string _recallBudgetText = "800";
    [ObservableProperty] private string _recallLimitText = "6";
    [ObservableProperty] private bool _captureEnabled = true;
    [ObservableProperty] private bool _hookEnabled = true;
    [ObservableProperty] private string _sleepBudgetText = "200";
    [ObservableProperty] private SettingsOption? _selectedSchedule;
    [ObservableProperty] private SettingsOption? _selectedMotion;
    [ObservableProperty] private SettingsOption? _selectedTheme;
    [ObservableProperty] private string _statusText = "";
    [ObservableProperty] private string _error = "";
    [ObservableProperty] private bool _hasError;
    [ObservableProperty] private string _validationError = "";
    [ObservableProperty] private bool _hasValidationError;
    [ObservableProperty] private bool _isDirty;
    [ObservableProperty] private int _dirtyCount;
    [ObservableProperty] private string _dirtyText = "没有未保存的更改";
    [ObservableProperty] private bool _canSave;
    [ObservableProperty] private bool _isSaving;
    [ObservableProperty] private bool _coreReadOnly;
    [ObservableProperty] private string _themeFact = "dark";
    [ObservableProperty] private string _densityFact = "compact";
    [ObservableProperty] private string _publishTargetText = "未设置";
    [ObservableProperty] private string _advancedReadOnlyText = "false";
    [ObservableProperty] private string _settingsPath = "";
    [ObservableProperty] private string _coreVersion = "—";
    [ObservableProperty] private string _homePath = "—";
    [ObservableProperty] private string _dbPath = "—";
    [ObservableProperty] private string _schemaText = "—";
    [ObservableProperty] private string _countsText = "—";
    [ObservableProperty] private string _dbSizeText = "—";
    [ObservableProperty] private string _readOnlyText = "—";

    public bool HasStatus => !string.IsNullOrWhiteSpace(StatusText);

    partial void OnErrorChanged(string value) => HasError = !string.IsNullOrWhiteSpace(value);
    partial void OnStatusTextChanged(string value) => OnPropertyChanged(nameof(HasStatus));
    partial void OnValidationErrorChanged(string value)
    {
        HasValidationError = !string.IsNullOrWhiteSpace(value);
        RecomputeCanSave();
    }
    partial void OnIsSavingChanged(bool value) => RecomputeCanSave();

    public event Action<SettingsDto>? Saved;

    public void Attach(ICoreClient client) => _client = client;

    public void SetCoreInfo(CoreInfo info)
    {
        CoreVersion = info.Version;
        HomePath = info.Home;
        DbPath = info.Db;
        SchemaText = info.SchemaVersion?.ToString() ?? "—";
        CountsText = info.Counts.Count == 0
            ? "—"
            : string.Join(" · ", info.Counts.Select(pair => $"{pair.Key} {pair.Value}"));
        DbSizeText = FormatBytes(info.DbBytes);
        ReadOnlyText = info.ReadOnly ? "是" : "否";
        CoreReadOnly = info.ReadOnly;
        RecomputeCanSave();
    }

    public async Task FocusAsync(string? id)
    {
        if (_loaded is null) await LoadAsync();
    }

    public async Task RefreshAsync()
    {
        if (IsDirty)
        {
            StatusText = "";
            Error = "有未保存的更改；先保存或撤销，再刷新。";
            return;
        }
        await LoadAsync();
    }

    [RelayCommand]
    public async Task LoadAsync()
    {
        if (_client is null) return;
        try
        {
            var envelope = await _client.GetSettingsAsync();
            SettingsPath = envelope.Path;
            Apply(envelope.Settings);
            Error = "";
            StatusText = "已加载";
            _statusSink?.SetStatus("设置已加载");
        }
        catch (Exception ex)
        {
            Error = "加载失败：" + ex.Message;
        }
    }

    [RelayCommand]
    public async Task ReloadAsync() => await LoadAsync();

    private void Apply(SettingsDto settings)
    {
        _loading = true;
        RecallBudgetText = settings.Recall.Budget.ToString();
        RecallLimitText = settings.Recall.Limit.ToString();
        CaptureEnabled = settings.Capture.Enabled;
        HookEnabled = settings.Capture.Hook;
        SleepBudgetText = settings.Sleep.Budget.ToString();
        SelectedSchedule = Schedules.FirstOrDefault(option =>
            string.Equals(option.Value, settings.Sleep.Schedule, StringComparison.OrdinalIgnoreCase)) ?? Schedules[0];
        SelectedMotion = Motions.FirstOrDefault(option =>
            string.Equals(option.Value, settings.Appearance?.Motion, StringComparison.OrdinalIgnoreCase)) ?? Motions[0];
        SelectedTheme = Themes.FirstOrDefault(option =>
            string.Equals(option.Value, settings.Appearance?.Theme, StringComparison.OrdinalIgnoreCase)) ?? Themes[0];
        ThemeFact = settings.Appearance?.Theme ?? "dark";
        DensityFact = settings.Appearance?.Density ?? "compact";
        PublishTargetText = string.IsNullOrWhiteSpace(settings.Publish?.DefaultTarget)
            ? "未设置"
            : settings.Publish.DefaultTarget;
        AdvancedReadOnlyText = settings.Advanced?.ReadOnly == true
            ? "true（保存后生效；设置仍可保存）"
            : "false";
        _loaded = settings;
        _loading = false;
        MotionSettings.Apply(settings.Appearance?.Motion);
        ThemeService.Apply(settings.Appearance?.Theme);
        Validate();
        UpdateDirty();
    }

    private void OnPropertyChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (_loading || e.PropertyName is null) return;
        if (!FormProperties.Contains(e.PropertyName)) return;
        if (e.PropertyName == nameof(SelectedMotion))
        {
            MotionSettings.Apply(SelectedMotion?.Value);
        }
        else if (e.PropertyName == nameof(SelectedTheme))
        {
            ThemeService.Apply(SelectedTheme?.Value);
        }
        Validate();
        UpdateDirty();
    }

    /// <summary>
    /// Discards the live preview (theme/motion) and every unsaved field. Leaving
    /// settings without saving must leave the saved values in force; the next
    /// visit re-reads them from the core.
    /// </summary>
    public void Revert()
    {
        if (_loaded is null || !IsDirty) return;
        Apply(_loaded);
    }

    private void Validate()
    {
        string? error = null;
        if (!int.TryParse(RecallBudgetText.Trim(), out var budget) || budget is < 100 or > 4000)
        {
            error = "召回预算需是 100–4000 之间的整数。";
        }
        else if (!int.TryParse(RecallLimitText.Trim(), out var limit) || limit is < 1 or > 8)
        {
            error = "召回卡片上限需是 1–8 之间的整数。";
        }
        else if (!int.TryParse(SleepBudgetText.Trim(), out var sleepBudget) || sleepBudget is < 50 or > 2000)
        {
            error = "睡眠预算需是 50–2000 之间的整数。";
        }
        else if (SelectedSchedule is null)
        {
            error = "请选择睡眠计划。";
        }
        else if (SelectedMotion is null)
        {
            error = "请选择动效。";
        }
        else if (SelectedTheme is null)
        {
            error = "请选择主题。";
        }

        ValidationError = error ?? "";
    }

    private void UpdateDirty()
    {
        if (_loaded is null)
        {
            IsDirty = false;
            DirtyCount = 0;
            DirtyText = "没有未保存的更改";
            RecomputeCanSave();
            return;
        }

        var changes = 0;
        if (RecallBudgetText != _loaded.Recall.Budget.ToString()) changes++;
        if (RecallLimitText != _loaded.Recall.Limit.ToString()) changes++;
        if (CaptureEnabled != _loaded.Capture.Enabled) changes++;
        if (HookEnabled != _loaded.Capture.Hook) changes++;
        if (SleepBudgetText != _loaded.Sleep.Budget.ToString()) changes++;
        if (SelectedSchedule?.Value != _loaded.Sleep.Schedule) changes++;
        if (SelectedMotion?.Value != _loaded.Appearance?.Motion) changes++;
        if (SelectedTheme?.Value != _loaded.Appearance?.Theme) changes++;

        IsDirty = changes > 0;
        DirtyCount = changes;
        DirtyText = changes == 0 ? "没有未保存的更改" : $"未保存的更改 · {changes} 项";
        RecomputeCanSave();
    }

    private void RecomputeCanSave()
    {
        // Read-only Core rejects the other write routes but still accepts a
        // settings save, so read-only must not block this page's save.
        CanSave = _loaded is not null && IsDirty && !HasValidationError && !IsSaving;
    }

    [RelayCommand]
    public async Task SaveAsync()
    {
        if (_client is null || _loaded is null) return;
        Validate();
        if (HasValidationError)
        {
            StatusText = "";
            return;
        }

        var appearance = _loaded.Appearance ?? new AppearanceSettings("dark", "compact", "full");
        var settings = _loaded with
        {
            Recall = new RecallSettings(
                int.Parse(RecallBudgetText.Trim()),
                int.Parse(RecallLimitText.Trim())),
            Capture = new CaptureSettings(CaptureEnabled, HookEnabled),
            Sleep = new SleepSettings(SelectedSchedule!.Value, int.Parse(SleepBudgetText.Trim())),
            Appearance = appearance with
            {
                Theme = SelectedTheme!.Value,
                Motion = SelectedMotion!.Value,
            },
        };

        IsSaving = true;
        Error = "";
        try
        {
            var result = await _client.SaveSettingsAsync(settings);
            Apply(result.Settings);
            if (!result.Saved)
            {
                Error = "Core 未写入设置。";
                StatusText = "";
            }
            else
            {
                StatusText = result.Changes.Count == 0
                    ? "没有变化"
                    : $"已保存 · {result.Changes.Count} 项更改";
                _statusSink?.SetStatus(StatusText);
                Saved?.Invoke(result.Settings);
            }
        }
        catch (Exception ex)
        {
            Error = "保存失败：" + ex.Message;
            _statusSink?.SetStatus("设置保存失败");
        }
        finally
        {
            IsSaving = false;
        }
    }

    private static string FormatBytes(long bytes)
    {
        if (bytes < 1024) return $"{bytes} B";
        if (bytes < 1024 * 1024) return $"{bytes / 1024.0:0.0} KB";
        return $"{bytes / (1024.0 * 1024.0):0.0} MB";
    }
}

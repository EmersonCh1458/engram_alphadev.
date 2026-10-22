using System.Collections.ObjectModel;
using Avalonia.Media;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

public sealed record HostRowVm(
    string Host,
    string Label,
    string MaturityText,
    IBrush MaturityBrush,
    string DetectedText,
    bool Detected,
    string InstalledText,
    bool Installed,
    string ManagedText);

public sealed record HostEvidenceVm(string Label, string Value, string StateText, IBrush StateBrush);

public sealed record ManagedFileVm(string Kind, string Path, string RowsText)
{
    public bool HasRows => !string.IsNullOrWhiteSpace(RowsText);
}

public sealed record DoctorCheckVm(string Id, string Status, string Detail, IBrush StatusBrush);

/// <summary>
/// Host integration matrix. Read-only on purpose: installing writes the user's
/// global host config (AGENTS.md, profile patches), so the app shows exactly
/// what is installed and hands over the command instead of running it silently.
/// The only action here is the doctor, which writes nothing.
/// </summary>
public partial class HostsViewModel : ObservableObject, IPage
{
    private static readonly IBrush OkBrush = SolidColorBrush.Parse("#7FA88F");
    private static readonly IBrush WarnBrush = SolidColorBrush.Parse("#D9B26A");
    private static readonly IBrush BadBrush = SolidColorBrush.Parse("#D96C5F");
    private static readonly IBrush DimBrush = SolidColorBrush.Parse("#A39D91");

    private readonly IStatusSink? _statusSink;
    private CoreClient? _client;

    public HostsViewModel(INavigator? navigator = null, IStatusSink? statusSink = null)
    {
        _statusSink = statusSink;
    }

    public ObservableCollection<HostRowVm> Rows { get; } = [];
    public ObservableCollection<HostEvidenceVm> Evidence { get; } = [];
    public ObservableCollection<ManagedFileVm> ManagedFiles { get; } = [];
    public ObservableCollection<DoctorCheckVm> Checks { get; } = [];

    [ObservableProperty] private HostRowVm? _selected;
    [ObservableProperty] private string _homePath = "";
    [ObservableProperty] private string _detailTitle = "";
    [ObservableProperty] private string _detailNote = "";
    [ObservableProperty] private string _maturityText = "";
    [ObservableProperty] private string _installedText = "";
    [ObservableProperty] private string _mcpPath = "";
    [ObservableProperty] private string _mdPath = "";
    [ObservableProperty] private string _installCommand = "";
    [ObservableProperty] private string _uninstallCommand = "";
    [ObservableProperty] private string _doctorSummary = "";
    [ObservableProperty] private string _error = "";
    [ObservableProperty] private bool _hasError;
    [ObservableProperty] private bool _isBusy;
    [ObservableProperty] private bool _hasSelection;
    [ObservableProperty] private bool _hasChecks;
    [ObservableProperty] private bool _hasManagedFiles;

    partial void OnErrorChanged(string value) => HasError = !string.IsNullOrWhiteSpace(value);

    partial void OnSelectedChanged(HostRowVm? value)
    {
        HasSelection = value is not null;
        ApplySelection(value);
    }

    public void Attach(CoreClient client) => _client = client;

    public async Task FocusAsync(string? id) => await RefreshAsync();

    public async Task RefreshAsync()
    {
        if (_client is null) return;
        IsBusy = true;
        try
        {
            var data = await _client.GetHostsAsync();
            Apply(data);
            Error = "";
        }
        catch (Exception ex)
        {
            Error = "读取宿主矩阵失败：" + ex.Message;
        }
        finally
        {
            IsBusy = false;
        }
    }

    /// <summary>Pure state application: testable without HTTP.</summary>
    public void Apply(HostsDto data)
    {
        var keep = Selected?.Host;
        HomePath = data.Home;
        _raw.Clear();
        _raw.AddRange(data.Hosts);
        Rows.Clear();
        foreach (var row in data.Hosts)
        {
            Rows.Add(new HostRowVm(
                row.Host,
                string.IsNullOrWhiteSpace(row.Label) ? row.Host : row.Label!,
                MaturityLabel(row.Maturity),
                MaturityColor(row.Maturity),
                row.Detected ? (row.Cli ? "已检测（含 CLI）" : "已检测") : "未检测到",
                row.Detected,
                row.Installed ? "已接入" : "未接入",
                row.Installed,
                row.Managed?.Count > 0 ? row.Managed.Count + " 个受管文件" : "—"));
        }

        Selected = Rows.FirstOrDefault(row => row.Host == keep)
                   ?? Rows.FirstOrDefault(row => row.Detected && row.Installed)
                   ?? Rows.FirstOrDefault(row => row.Detected)
                   ?? Rows.FirstOrDefault();
        if (!string.IsNullOrWhiteSpace(data.StateError)) Error = data.StateError!;
    }

    private static string MaturityLabel(string? maturity) => maturity switch
    {
        "verified" => "已验证",
        "config-only" => "仅配置",
        "experimental" => "实验性",
        "unsupported" => "不支持",
        null or "" => "—",
        _ => maturity!,
    };

    private static IBrush MaturityColor(string? maturity) => maturity switch
    {
        "verified" => OkBrush,
        "config-only" => WarnBrush,
        "unsupported" => BadBrush,
        _ => DimBrush,
    };

    private readonly List<HostRowDto> _raw = [];
    private void ApplySelection(HostRowVm? row)
    {
        Evidence.Clear();
        ManagedFiles.Clear();
        InstallCommand = "";
        UninstallCommand = "";
        if (row is null) { HasManagedFiles = false; return; }

        var source = _raw.FirstOrDefault(item => item.Host == row.Host);
        DetailTitle = row.Label + " · " + row.Host;
        MaturityText = row.MaturityText;
        InstalledText = row.Installed ? "已接入" + (InstalledAt(source) is { Length: > 0 } at ? " · " + at : "") : "未接入";
        DetailNote = source?.Note ?? "";
        McpPath = source?.Mcp?.Path ?? "";
        MdPath = source?.Md?.Path ?? "";
        InstallCommand = source?.Command ?? ("engram install --host " + row.Host);
        UninstallCommand = "engram uninstall --host " + row.Host;
        DoctorSummary = "";

        foreach (var item in source?.Evidence ?? [])
            Evidence.Add(new HostEvidenceVm(
                item.Label ?? "", item.Value ?? "",
                item.Present ? "存在" : "缺失", item.Present ? OkBrush : DimBrush));
        foreach (var file in source?.Managed ?? [])
            ManagedFiles.Add(new ManagedFileVm(
                file.Kind ?? "file", file.Path ?? "",
                file.Rows is { Count: > 0 } ? string.Join(" · ", file.Rows) : ""));
        HasManagedFiles = ManagedFiles.Count > 0;
    }

    private static string InstalledAt(HostRowDto? row) =>
        string.IsNullOrWhiteSpace(row?.InstalledAt) ? "" : row!.InstalledAt!;

    /// <summary>Pure: also what the tests and the contract fixture drive.</summary>
    public void ApplyDoctor(DoctorDto doctor)
    {
        Checks.Clear();
        foreach (var check in doctor.Checks)
            Checks.Add(new DoctorCheckVm(
                check.Id, check.Status, check.Detail,
                check.Status switch
                {
                    "ok" => OkBrush,
                    "warn" => WarnBrush,
                    "fail" => BadBrush,
                    _ => DimBrush,
                }));
        var failures = doctor.Checks.Count(check => check.Status is "fail" or "bad");
        var warns = doctor.Checks.Count(check => check.Status == "warn");
        DoctorSummary = failures == 0 && warns == 0
            ? "全部通过（" + doctor.Checks.Count + " 项）"
            : $"失败 {failures} · 警告 {warns} · 共 {doctor.Checks.Count} 项";
        HasChecks = Checks.Count > 0;
    }

    [RelayCommand]
    public async Task RunDoctorAsync()
    {
        if (_client is null || Selected is null) return;
        IsBusy = true;
        try
        {
            var doctor = await _client.DoctorAsync(Selected.Host);
            ApplyDoctor(doctor);
            _statusSink?.SetStatus($"{Selected.Host} 体检完成：{DoctorSummary}");
            Error = "";
        }
        catch (Exception ex)
        {
            Error = "体检失败：" + ex.Message;
        }
        finally
        {
            IsBusy = false;
        }
    }
}

using System.Collections.ObjectModel;
using System.IO;
using System.Text.Json;
using Avalonia.Media;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

/// <summary>Row / entry view models for the models page.</summary>
/// <summary>
/// One model role. The server treats a missing `path` as "inherit the
/// config.json template" and `mmproj: ""` as "clear the inherited projector",
/// so the row keeps the effective values it showed at load time and only sends
/// the fields the user actually touched.
/// </summary>
public sealed partial class ModelRoleRow : ObservableObject
{
    private readonly ModelRoleDto _role;
    private readonly Action _changed;
    private readonly ObservableCollection<ScannedModelDto> _modelCandidates;
    private readonly ObservableCollection<ScannedModelDto> _mmprojCandidates;
    private bool _loading = true;
    private bool _syncingSelection;

    public ModelRoleRow(
        ModelRoleDto role,
        Action changed,
        ObservableCollection<ScannedModelDto> modelCandidates,
        ObservableCollection<ScannedModelDto> mmprojCandidates)
    {
        _role = role;
        _changed = changed;
        _modelCandidates = modelCandidates;
        _mmprojCandidates = mmprojCandidates;
        LoadedPath = role.Path ?? "";
        LoadedMmproj = role.Mmproj ?? "";
        _pathText = LoadedPath;
        _mmprojText = LoadedMmproj;
        _loading = false;
        RefreshSelection();
    }

    /// <summary>Scan results shared by every role card: a ComboBox per role
    /// points at the same two observable lists, so one scan feeds all of them.</summary>
    public ObservableCollection<ScannedModelDto> ModelCandidates => _modelCandidates;

    public ObservableCollection<ScannedModelDto> MmprojCandidates => _mmprojCandidates;

    public string Name => _role.Name;

    public bool Required => _role.Required;

    /// <summary>The value the page loaded: an edited row sends `null` for an
    /// emptied path, so "cleared" and "was already empty" must stay apart.</summary>
    public string LoadedPath { get; }

    public string LoadedMmproj { get; }

    public string SourceText => _role.Source switch
    {
        "settings" => "自定义",
        "template" => "模板",
        "default" => "默认",
        _ => _role.Source,
    };

    public string RoleFact => Required ? $"必需 · {SourceText}" : SourceText;

    public string SizeText => ModelsViewModel.FormatBytes(_role.SizeBytes);

    public string PathStateText => LoadedPath.Length == 0
        ? "未设置"
        : _role.Exists ? "存在" : "缺失";

    public IBrush PathStateBrush => LoadedPath.Length == 0
        ? Display.Token("TextFaint", "#6E6A62")
        : _role.Exists ? Display.Token("Ok", "#7FA88F") : Display.Token("Bad", "#D96C5F");

    public string MmprojStateText => LoadedMmproj.Length == 0
        ? "未设置"
        : _role.MmprojExists ? "存在" : "缺失";

    public IBrush MmprojStateBrush => LoadedMmproj.Length == 0
        ? Display.Token("TextFaint", "#6E6A62")
        : _role.MmprojExists ? Display.Token("Ok", "#7FA88F") : Display.Token("Bad", "#D96C5F");

    [ObservableProperty] private string _pathText = "";
    [ObservableProperty] private string _mmprojText = "";

    /// <summary>The picked scan result, or null when the text is empty or names
    /// a file outside the scanned root; the TextBox stays editable, so an
    /// absolute path is still a first-class way to set a role.</summary>
    [ObservableProperty] private ScannedModelDto? _selectedModel;

    /// <summary>Same idea for the projector; `null` means "nothing picked",
    /// while an empty MmprojText keeps its `mmproj: ""` wire meaning.</summary>
    [ObservableProperty] private ScannedModelDto? _selectedMmproj;

    partial void OnPathTextChanged(string value)
    {
        if (_loading) return;
        RefreshSelection();
        _changed();
    }

    partial void OnMmprojTextChanged(string value)
    {
        if (_loading) return;
        RefreshSelection();
        _changed();
    }

    /// <summary>Picking writes the portable `rel_path`; the text change then
    /// runs the normal dirty-tracking path, so a pick is one edit, not a
    /// separate state.</summary>
    partial void OnSelectedModelChanged(ScannedModelDto? value)
    {
        if (_loading || _syncingSelection || value is null) return;
        PathText = value.RelPath;
    }

    partial void OnSelectedMmprojChanged(ScannedModelDto? value)
    {
        if (_loading || _syncingSelection || value is null) return;
        MmprojText = value.RelPath;
    }

    /// <summary>Re-derives both ComboBox selections from the current text.
    /// Never writes the text itself, so it is safe after a scan, a revert or a
    /// reload where the user's input must survive untouched.</summary>
    public void RefreshSelection()
    {
        var model = FindCandidate(_modelCandidates, PathText);
        var projector = FindCandidate(_mmprojCandidates, MmprojText);
        _syncingSelection = true;
        try
        {
            SelectedModel = model;
            SelectedMmproj = projector;
        }
        finally
        {
            _syncingSelection = false;
        }
    }

    private static ScannedModelDto? FindCandidate(
        IEnumerable<ScannedModelDto> candidates, string text)
    {
        var wanted = text.Trim();
        if (wanted.Length == 0) return null;
        foreach (var candidate in candidates)
        {
            // A saved relative path matches RelPath; a manually typed absolute
            // path matches Path, so both stay reflected in the dropdown.
            if (candidate.RelPath == wanted || candidate.Path == wanted) return candidate;
        }
        return null;
    }

    /// <summary>`null` removes this role's override, so the config.json
    /// template (or the default) applies again.</summary>
    [RelayCommand]
    private void ResetPath() => PathText = "";

    /// <summary>`""` is not "unset" on the wire: it explicitly drops a
    /// projector that the template provides.</summary>
    [RelayCommand]
    private void ClearMmproj() => MmprojText = "";
}

/// <summary>A problem reported by the Core for the whole page or one role.</summary>
public sealed class ModelProblemRow
{
    public ModelProblemRow(ModelProblemDto problem)
    {
        Id = problem.Id;
        Level = problem.Level;
        Message = problem.Message;
        Role = problem.Role ?? "";
        IsError = problem.Level == "error";
        IsWarning = !IsError;
        LevelText = IsError ? "错误" : "警告";
        DisplayText = string.IsNullOrWhiteSpace(Role) ? Message : $"{Message}（{Role}）";
        Brush = IsError
            ? Display.Token("Bad", "#D96C5F")
            : Display.Token("Warn", "#D9B26A");
    }

    public string Id { get; }
    public string Level { get; }
    public string Message { get; }
    public string Role { get; }
    public bool IsError { get; }
    public bool IsWarning { get; }
    public string LevelText { get; }
    public string DisplayText { get; }
    public IBrush Brush { get; }
}

/// <summary>One planned file move, flattened for the dry-run list.</summary>
public sealed class MigrationFileRow
{
    public MigrationFileRow(MigrationFileDto file)
    {
        Role = file.Role;
        KindText = file.Kind == "mmproj" ? "投影" : "模型";
        Action = file.Action;
        ActionText = file.Action switch
        {
            "copy" => "复制",
            "skip" => "跳过",
            "conflict" => "冲突",
            _ => file.Action,
        };
        Source = file.Source;
        Target = file.Target;
        SizeText = ModelsViewModel.FormatBytes(file.Size);
        Brush = file.Action switch
        {
            "conflict" => Display.Token("Bad", "#D96C5F"),
            "skip" => Display.Token("Warn", "#D9B26A"),
            _ => Display.Token("Ok", "#7FA88F"),
        };
    }

    public string Role { get; }
    public string KindText { get; }
    public string Action { get; }
    public string ActionText { get; }
    public string Source { get; }
    public string Target { get; }
    public string SizeText { get; }
    public IBrush Brush { get; }

    public string Detail => $"{Role} · {KindText} · {SizeText}";
}

/// <summary>A `.gguf` listed under the current root via /api/models/browse.</summary>
public sealed record BrowseEntryRow(string Name, string SizeText, string Path);

namespace Engram.App.Models;

// Host matrix contract (/api/hosts) and the read-only health check (/api/doctor).
// Field shapes were captured from a real `serve` against the real home, so a
// renamed key fails the contract test instead of blanking the page.

public sealed record HostEvidenceDto(
    string? Kind = null,
    string? Label = null,
    string? Value = null,
    bool Present = false);

public sealed record HostFaceDto(
    string? Path = null,
    string? Format = null,
    string? Scope = null,
    bool Writable = false,
    string? Key = null);

public sealed record ManagedFileDto(
    string? Kind = null,
    string? Path = null,
    List<string>? Rows = null);

public sealed record HostRowDto(
    string Host,
    string? Label = null,
    bool Detected = false,
    bool Cli = false,
    List<HostEvidenceDto>? Evidence = null,
    string? Maturity = null,
    HostFaceDto? Md = null,
    HostFaceDto? Mcp = null,
    bool Hook = false,
    string? Note = null,
    string? Docs = null,
    bool Installed = false,
    string? InstalledAt = null,
    List<ManagedFileDto>? Managed = null,
    string? Command = null);

public sealed record HostsDto(
    string Home,
    List<HostRowDto> Hosts,
    string? StateError = null);

public sealed record DoctorCheckDto(string Id, string Status, string Detail);

public sealed record DoctorDto(string Host, List<DoctorCheckDto> Checks);

namespace LostArk.Archive.Core.Ipk;

public sealed record IpkDecryptionResult(
    bool Success,
    IpkPayloadKind PayloadKind,
    string Region,
    string LogicalPathPrefix,
    string SuggestedExtension,
    string Message,
    byte[]? Payload
);

using System.Net;
using Microsoft.Extensions.Logging;
using WorkforceOS.Agent.Api;
using WorkforceOS.Agent.Security;

namespace WorkforceOS.Agent.Enrollment;

public sealed class EnrollmentService
{
    private readonly MachineIdentityProvider
        _machineIdentityProvider;

    private readonly WorkforceApiClient
        _apiClient;

    private readonly DeviceCredentialStore
        _credentialStore;

    private readonly ILogger<EnrollmentService>
        _logger;

    public EnrollmentService(
        MachineIdentityProvider machineIdentityProvider,
        WorkforceApiClient apiClient,
        DeviceCredentialStore credentialStore,
        ILogger<EnrollmentService> logger
    )
    {
        _machineIdentityProvider =
            machineIdentityProvider;

        _apiClient =
            apiClient;

        _credentialStore =
            credentialStore;

        _logger =
            logger;
    }

    // =====================================================
    // CURRENT ENROLLMENT STATE
    // =====================================================

    public async Task<bool> IsEnrolledAsync(
        CancellationToken cancellationToken = default
    )
    {
        DeviceCredentials? credentials =
            await _credentialStore.LoadAsync(
                cancellationToken
            );

        return
            credentials is not null
            && credentials.IsValid()
            && !credentials.RecoveryPending;
    }

    public Task<DeviceCredentials?> GetCredentialsAsync(
        CancellationToken cancellationToken = default
    )
    {
        return GetConfirmedCredentialsAsync(cancellationToken);
    }

    private async Task<DeviceCredentials?> GetConfirmedCredentialsAsync(
        CancellationToken cancellationToken
    )
    {
        DeviceCredentials? found = await _credentialStore.LoadAsync(cancellationToken);
        return found?.RecoveryPending == true ? null : found;
    }

    // =====================================================
    // ENROLLMENT
    // =====================================================

    public async Task<DeviceCredentials> EnrollAsync(
        string activationCode,
        CancellationToken cancellationToken = default
    )
    {
        string normalizedActivationCode =
            NormalizeActivationCode(
                activationCode
            );

        DeviceCredentials? existingCredentials =
            await _credentialStore.LoadAsync(
                cancellationToken
            );

        if (existingCredentials is not null && existingCredentials.IsValid())
        {
            if (existingCredentials.RecoveryPending)
            {
                try
                {
                    // Explicit, employee-triggered resume. No new code required.
                    await _apiClient.ConfirmRecoveryAsync(existingCredentials, cancellationToken);
                    DeviceCredentials completed = existingCredentials with { RecoveryPending = false };
                    await _credentialStore.SaveAsync(completed, cancellationToken);
                    return completed;
                }
                catch (WorkforceApiException exc) when (
                    !string.Equals(normalizedActivationCode, "resume", StringComparison.Ordinal) &&
                    exc.StatusCode is HttpStatusCode.NotFound or HttpStatusCode.Conflict or
                        HttpStatusCode.BadRequest or HttpStatusCode.Gone or HttpStatusCode.UnprocessableEntity)
                {
                    // Previous credential was revoked/expired by the backend.
                    // A NEW owner-authorized invitation must still validate at
                    // the server before anything overwrites the local record.
                    // Network errors do NOT trigger this fallback.
                    _logger.LogWarning("A prior recovery could not be resumed. Validating a new owner-approved enrollment.");
                }
            }
            else
            {
                throw new InvalidOperationException(
                    "This WorkforceOS Agent installation is already enrolled."
                );
            }
        }

        MachineIdentity identity =
            await _machineIdentityProvider.GetAsync(
                cancellationToken
            );

        DeviceRegistrationRequest request =
            new()
            {
                ActivationCode =
                    normalizedActivationCode,

                Hostname =
                    identity.Hostname,

                OsName =
                    identity.OperatingSystem,

                OsVersion =
                    identity.OperatingSystemVersion,

                Architecture =
                    identity.Architecture,

                AgentVersion =
                    identity.AgentVersion,

                AgentIdentifier =
                    identity.AgentIdentifier
            };

        _logger.LogInformation(
            "Registering WorkforceOS Agent for machine {Hostname}.",
            identity.Hostname
        );

        DeviceRegistrationResponse response =
            await _apiClient.RegisterDeviceAsync(
                request,
                cancellationToken
            );

        DeviceCredentials credentials =
            new()
            {
                DeviceUuid =
                    response.Credential.DeviceUuid,

                DeviceSecret =
                    response.Credential.DeviceSecret,

                StoredAt =
                    DateTimeOffset.UtcNow,

                FormatVersion =
                    DeviceCredentials.CurrentFormatVersion,

                RecoveryPending = response.RecoveryConfirmationRequired
            };

        if (
            !credentials.IsValid()
        )
        {
            throw new InvalidOperationException(
                "Backend returned invalid WorkforceOS device credentials."
            );
        }

        await _credentialStore.SaveAsync(
            credentials,
            cancellationToken
        );

        if (credentials.RecoveryPending)
        {
            // ACK only AFTER the encrypted credential is durably saved.
            // If ACK fails, the old server credential stays valid; this
            // local record remains pending for an explicit resume attempt.
            await _apiClient.ConfirmRecoveryAsync(credentials, cancellationToken);
            credentials = credentials with { RecoveryPending = false };
            await _credentialStore.SaveAsync(credentials, cancellationToken);
        }

        _logger.LogInformation(
            "WorkforceOS Agent enrollment completed for device {DeviceUuid}.",
            credentials.DeviceUuid
        );

        return credentials;
    }

    // =====================================================
    // LOCAL RESET
    // =====================================================

    public async Task ClearLocalEnrollmentAsync(
        CancellationToken cancellationToken = default
    )
    {
        await _credentialStore.DeleteAsync(
            cancellationToken
        );

        _logger.LogInformation(
            "Local WorkforceOS Agent enrollment credentials were removed."
        );
    }

    // =====================================================
    // HELPERS
    // =====================================================

    private static string NormalizeActivationCode(
        string activationCode
    )
    {
        if (
            string.IsNullOrWhiteSpace(
                activationCode
            )
        )
        {
            throw new ArgumentException(
                "Activation code is required.",
                nameof(activationCode)
            );
        }

        string normalized =
            activationCode.Trim();

        if (
            normalized.Length < 6
        )
        {
            throw new ArgumentException(
                "Activation code is invalid.",
                nameof(activationCode)
            );
        }

        if (
            normalized.Length > 256
        )
        {
            throw new ArgumentException(
                "Activation code is invalid.",
                nameof(activationCode)
            );
        }

        return normalized;
    }
}
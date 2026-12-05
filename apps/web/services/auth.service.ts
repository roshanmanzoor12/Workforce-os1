import {
  api,
} from "@/lib/api/client";

import { beginRuntimeLogout, finishRuntimeLogout, currentRuntimeWorkspace } from "@/lib/workspace/runtime-logout";

import {
  clearAuthSession,
  getAuthSession,
  saveAuthSession,
  updateStoredUser,
} from "@/lib/auth/session";

import type {
  CurrentUserResponse,
  EmailVerificationResponse,
  ForgotPasswordRequest,
  ForgotPasswordResponse,
  LoginRequest,
  LogoutAllResponse,
  LogoutResponse,
  OAuthAuthorizationResponse,
  OAuthExchangeRequest,
  OAuthExchangeResponse,
  OAuthIntent,
  ResendVerificationRequest,
  ResetPasswordRequest,
  ResetPasswordResponse,
  SessionsResponse,
  SignupRequest,
  SignupResponse,
  TokenResponse,
  VerifyEmailRequest,
  VerifyResetOtpRequest,
  VerifyResetOtpResponse,
} from "@/types/auth";


function getWebDeviceName():
  string {
  if (
    typeof navigator ===
    "undefined"
  ) {
    return "Workforce OS Web";
  }

  const platform =
    navigator.platform?.trim();

  return platform
    ? `Workforce OS Web - ${platform}`
    : "Workforce OS Web";
}


async function login(
  payload: LoginRequest,
): Promise<TokenResponse> {
  return api.post<TokenResponse>(
    "/auth/login",
    payload,
    {
      auth: false,

      retryOnUnauthorized:
        false,

      headers: {
        "X-Device-Name":
          getWebDeviceName(),
      },
    },
  );
}


async function signup(
  payload: SignupRequest,
): Promise<SignupResponse> {
  return api.post<SignupResponse>(
    "/auth/signup",
    payload,
    {
      auth:
        false,

      retryOnUnauthorized:
        false,
    },
  );
}


async function verifyEmail(
  payload:
    VerifyEmailRequest,
): Promise<EmailVerificationResponse> {
  return api.post<EmailVerificationResponse>(
    "/auth/verify-email",
    payload,
    {
      auth:
        false,

      retryOnUnauthorized:
        false,
    },
  );
}


async function resendVerification(
  payload:
    ResendVerificationRequest,
): Promise<EmailVerificationResponse> {
  return api.post<EmailVerificationResponse>(
    "/auth/resend-verification",
    payload,
    {
      auth:
        false,

      retryOnUnauthorized:
        false,
    },
  );
}


async function forgotPassword(
  payload:
    ForgotPasswordRequest,
): Promise<ForgotPasswordResponse> {
  return api.post<ForgotPasswordResponse>(
    "/auth/forgot-password",
    payload,
    {
      auth:
        false,

      retryOnUnauthorized:
        false,
    },
  );
}


async function verifyResetOtp(
  payload:
    VerifyResetOtpRequest,
): Promise<VerifyResetOtpResponse> {
  return api.post<VerifyResetOtpResponse>(
    "/auth/verify-reset-otp",
    payload,
    {
      auth:
        false,

      retryOnUnauthorized:
        false,
    },
  );
}


async function resetPassword(
  payload:
    ResetPasswordRequest,
): Promise<ResetPasswordResponse> {
  return api.post<ResetPasswordResponse>(
    "/auth/reset-password",
    payload,
    {
      auth:
        false,

      retryOnUnauthorized:
        false,
    },
  );
}


async function getCurrentUser():
  Promise<CurrentUserResponse> {
  const requestUserId = getAuthSession()?.user?.id;
  const response =
    await api.get<CurrentUserResponse>(
      "/auth/me",
    );

  if (requestUserId && getAuthSession()?.user?.id === requestUserId && response.user.id === requestUserId) {
    updateStoredUser(response.user);
  }

  return response;
}


async function getVerifiedCurrentUser():
  Promise<CurrentUserResponse> {
  const requestUserId = getAuthSession()?.user?.id;
  const response =
    await api.get<CurrentUserResponse>(
      "/auth/me/verified",
    );

  if (requestUserId && getAuthSession()?.user?.id === requestUserId && response.user.id === requestUserId) {
    updateStoredUser(response.user);
  }

  return response;
}


async function getSessions():
  Promise<SessionsResponse> {
  return api.get<SessionsResponse>(
    "/auth/sessions",
  );
}


async function revokeSession(
  sessionId: string,
): Promise<LogoutResponse> {
  return api.delete<LogoutResponse>(
    `/auth/sessions/${sessionId}`,
  );
}


// Use this tab's actual runtime workspace and captured bearer token.
// A failed stop does not prevent logout. Server lease expiry remains the fallback.
async function stopWorkspaceBeforeLogout(session: NonNullable<ReturnType<typeof getAuthSession>>): Promise<void> {
  const workspaceId = currentRuntimeWorkspace(session.user?.id);
  if (!workspaceId || !session.accessToken) return;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 4000);
  try {
    await api.request(`/workspaces/${workspaceId}/agent-runtime/stop-workspace`,
      { method: "POST", signal: controller.signal },
      { token: session.accessToken, retryOnUnauthorized: false });
  } catch {
    console.warn("Workspace runtime stop not confirmed; server lease expiry remains the fallback.");
  } finally { clearTimeout(timer); }
}

async function logout(): Promise<LogoutResponse | null> {
  const session = getAuthSession();
  if (!session) { clearAuthSession(); return null; }
  beginRuntimeLogout();
  try {
    await stopWorkspaceBeforeLogout(session);
    return await api.post<LogoutResponse>("/auth/logout", { refresh_token: session.refreshToken },
      { auth: false, retryOnUnauthorized: false });
  } finally {
    try {
      if (getAuthSession()?.user?.id === session?.user?.id) clearAuthSession();
    } finally { finishRuntimeLogout(); }
  }
}

async function logoutAll(): Promise<LogoutAllResponse> {
  const session = getAuthSession();
  beginRuntimeLogout();
  try {
    if (session) await stopWorkspaceBeforeLogout(session);
    // Preserve the existing authentication refresh behavior for logout-all.
    if (getAuthSession()?.user?.id !== session?.user?.id) throw new Error("Account changed during logout.");
    return await api.post<LogoutAllResponse>("/auth/logout-all");
  } finally {
    try {
      if (getAuthSession()?.user?.id === session?.user?.id) clearAuthSession();
    } finally { finishRuntimeLogout(); }
  }
}


async function getGoogleAuthorization(
  intent:
    OAuthIntent =
      "login",
  rememberMe =
    false,
): Promise<OAuthAuthorizationResponse> {
  const query =
    new URLSearchParams({
      intent,

      remember_me:
        String(
          rememberMe,
        ),
    });

  return api.get<OAuthAuthorizationResponse>(
    `/auth/oauth/google/authorize?${query.toString()}`,
    {
      auth:
        false,

      retryOnUnauthorized:
        false,
    },
  );
}


async function exchangeOAuthCode(
  payload:
    OAuthExchangeRequest,
): Promise<OAuthExchangeResponse> {
  return api.post<OAuthExchangeResponse>(
    "/auth/oauth/exchange",
    payload,
    {
      auth:
        false,

      retryOnUnauthorized:
        false,

      headers: {
        "X-Device-Name":
          getWebDeviceName(),
      },
    },
  );
}


export const authService = {
  login,
  signup,

  verifyEmail,
  resendVerification,

  forgotPassword,
  verifyResetOtp,
  resetPassword,

  getCurrentUser,
  getVerifiedCurrentUser,

  getSessions,
  revokeSession,

  logout,
  logoutAll,

  getGoogleAuthorization,
  exchangeOAuthCode,
};


export function persistLogin(
  response:
    TokenResponse,
  rememberMe:
    boolean,
): void {
  saveAuthSession(
    response,
    rememberMe,
  );
}
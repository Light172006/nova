"""Start the actual host with a stable PID for Windows lifecycle fixtures."""
import psutil
import win32api
import win32con
import win32security as security


def start_release(args, **kwargs):
    # Match the native bootstrapper's private creation default. This lets the
    # observer retain the host handle even for immediate-termination tests.
    token = security.OpenProcessToken(win32api.GetCurrentProcess(),
                                      win32con.TOKEN_QUERY | win32con.TOKEN_ADJUST_DEFAULT)
    try:
        original = security.GetTokenInformation(token, security.TokenDefaultDacl)
        user, _ = security.GetTokenInformation(token, security.TokenUser)
        sid = security.ConvertSidToStringSid(user)
        acl = security.ConvertStringSecurityDescriptorToSecurityDescriptor(
            f"D:(A;;GA;;;{sid})(A;;GA;;;SY)", 1).GetSecurityDescriptorDacl()
        security.SetTokenInformation(token, security.TokenDefaultDacl, acl)
        try:
            return psutil.Popen(args, **kwargs)
        finally:
            security.SetTokenInformation(token, security.TokenDefaultDacl, original)
    finally:
        token.Close()

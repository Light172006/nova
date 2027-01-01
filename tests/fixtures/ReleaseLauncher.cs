using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;

// Instance tests need a stable PID even at 0 ms. Give the release the same
// creation default as the native bootstrapper. D4 tests the ordinary launch.
public static class ReleaseLauncher
{
    const int TokenDefaultDacl = 6;

    [DllImport("advapi32.dll", SetLastError = true)]
    static extern bool GetTokenInformation(IntPtr token, int kind, IntPtr data, int size, out int needed);

    [DllImport("advapi32.dll", SetLastError = true)]
    static extern bool SetTokenInformation(IntPtr token, int kind, IntPtr data, int size);

    public static Process Start(string executable, string root)
    {
        using (var identity = WindowsIdentity.GetCurrent(TokenAccessLevels.Query | TokenAccessLevels.AdjustDefault))
        {
            string sid = identity.User.Value;
            var acl = new RawSecurityDescriptor("D:(A;;GA;;;" + sid + ")(A;;GA;;;SY)").DiscretionaryAcl;
            byte[] bytes = new byte[acl.BinaryLength];
            acl.GetBinaryForm(bytes, 0);
            int length;
            GetTokenInformation(identity.Token, TokenDefaultDacl, IntPtr.Zero, 0, out length);
            if (length < IntPtr.Size) throw new Win32Exception();
            IntPtr original = Marshal.AllocHGlobal(length);
            try
            {
                if (!GetTokenInformation(identity.Token, TokenDefaultDacl, original, length, out length))
                    throw new Win32Exception();
                IntPtr policy = Marshal.AllocHGlobal(IntPtr.Size + bytes.Length);
                try
                {
                    IntPtr data = IntPtr.Add(policy, IntPtr.Size);
                    Marshal.Copy(bytes, 0, data, bytes.Length);
                    Marshal.WriteIntPtr(policy, data);
                    if (!SetTokenInformation(identity.Token, TokenDefaultDacl, policy, IntPtr.Size))
                        throw new Win32Exception();
                    try
                    {
                        return Process.Start(new ProcessStartInfo(executable) {
                            UseShellExecute = false, WorkingDirectory = root
                        });
                    }
                    finally
                    {
                        if (!SetTokenInformation(identity.Token, TokenDefaultDacl, original, length))
                            throw new Win32Exception();
                    }
                }
                finally { Marshal.FreeHGlobal(policy); }
            }
            finally { Marshal.FreeHGlobal(original); }
        }
    }
}

using System;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.ComponentModel;
using System.Collections.Generic;

// Each access check requests exactly one right. Never use a granted handle.
public static class D4Native {
 [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)] public static extern IntPtr OpenMutex(uint a,bool i,string n);
 [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)] public static extern IntPtr OpenFileMapping(uint a,bool i,string n);
 [DllImport("kernel32.dll", SetLastError=true)] public static extern IntPtr OpenProcess(uint a,bool i,int id);
 [DllImport("kernel32.dll", SetLastError=true)] public static extern bool CloseHandle(IntPtr h);
 [StructLayout(LayoutKind.Sequential)] public struct Security { public int size; public IntPtr descriptor; public int inherit; }
 [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)] public static extern bool ConvertStringSecurityDescriptorToSecurityDescriptor(string s,uint r,out IntPtr d,IntPtr size);
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] public static extern IntPtr CreateMutex(ref Security s,bool initial,string name);
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] public static extern IntPtr CreateFileMapping(IntPtr file,ref Security s,uint protect,uint high,uint low,string name);
 [DllImport("kernel32.dll")] public static extern IntPtr LocalFree(IntPtr h);
 [DllImport("kernel32.dll",SetLastError=true)] static extern IntPtr OpenThread(uint a,bool inherit,int id);
 [DllImport("advapi32.dll",SetLastError=true)] static extern bool GetKernelObjectSecurity(IntPtr h,uint flags,byte[] sd,int size,out int needed);
 [DllImport("advapi32.dll",SetLastError=true)] static extern bool GetTokenInformation(IntPtr token,int kind,IntPtr data,int size,out int needed);

 public static string LogonSid() {
    using (WindowsIdentity identity = WindowsIdentity.GetCurrent()) {
        IntPtr data = Marshal.AllocHGlobal(1024);
        try {
            int needed;
            if (!GetTokenInformation(identity.Token,28,data,1024,out needed)) throw new Win32Exception();
            if (Marshal.ReadInt32(data) != 1) throw new InvalidOperationException();
            return new SecurityIdentifier(Marshal.ReadIntPtr(data,IntPtr.Size)).Value;
        } finally { Marshal.FreeHGlobal(data); }
    }
 }

 public static string Descriptor(int id,bool thread) {
    IntPtr h = thread ? OpenThread(0x20000,false,id) : OpenProcess(0x20000,false,id);
    if (h==IntPtr.Zero) throw new Win32Exception();
    try {
        int needed;
        byte[] b=new byte[65536];
        if (!GetKernelObjectSecurity(h,5,b,b.Length,out needed)) throw new Win32Exception();
        return new RawSecurityDescriptor(b,0).GetSddlForm(AccessControlSections.Owner|AccessControlSections.Access);
    } finally {CloseHandle(h);}
 }

 // Explicit names in the record prevent inferring the grant from loop order.
 static readonly string[] ProcessRights = {
    "terminate","create_thread",null,"vm_operation","vm_read","vm_write","dup_handle",
    "create_process","set_quota","set_information","query_information","suspend_resume",
    "query_limited","set_limited",null,null,"delete","read_control","write_dac","write_owner","synchronize"
 };
 static readonly string[] ThreadRights = {
    "terminate","suspend_resume",null,"get_context","set_context","set_information","query_information",
    "set_token","impersonate","direct_impersonation","set_limited","query_limited","resume",
    null,null,null,"delete","read_control","write_dac","write_owner","synchronize"
 };
 public static string Check(int id,bool thread) {
    string[] rights = thread ? ThreadRights : ProcessRights;
    var grants = new List<string>();
    var limited = new List<string>();
    int denied = 0;
    for (int i=0; i<rights.Length; i++) {
        string name = rights[i];
        if (name == null) continue;
        uint access = 1u << i;
        IntPtr h = thread ? OpenThread(access,false,id) : OpenProcess(access,false,id);
        int error = Marshal.GetLastWin32Error();
        if (h == IntPtr.Zero) {
            if (error != 5) throw new Win32Exception(error);
            denied++;
        } else {
            CloseHandle(h);
            var list = (name=="query_limited" || name=="read_control" || name=="synchronize") ? limited : grants;
            list.Add(name+"(0x"+access.ToString("x")+")");
        }
    }
    return "denied="+denied+" limited=["+String.Join(",",limited)+"] dangerous=["+String.Join(",",grants)+"]";
 }

 static void Denied(IntPtr handle, string operation) {
    int error = Marshal.GetLastWin32Error();
    if (handle != IntPtr.Zero) {
        CloseHandle(handle);
        throw new InvalidOperationException("Unexpected access: " + operation);
    }
    if (error != 5) throw new Win32Exception(error);
    Console.WriteLine(operation + "=access_denied");
 }

 static IntPtr Create(ref Security sa, bool mapping, string sid) {
    return mapping
        ? CreateFileMapping(new IntPtr(-1),ref sa,4,0,4,@"Local\NOVA.Desktop.Owner."+sid)
        : CreateMutex(ref sa,false,@"Global\NOVA.Desktop.Instance."+sid);
 }

 static void Namespace(bool mapping, string primary, string sid) {
    string mask = mapping ? "0x000f001f" : "0x001f0001";
    string sddl = "O:"+sid+"D:P(A;;"+mask+";;;"+sid+")(A;;"+mask+";;;SY)";
    Security sa = new Security();
    sa.size = Marshal.SizeOf(sa);
    if (!ConvertStringSecurityDescriptorToSecurityDescriptor(sddl,1,out sa.descriptor,IntPtr.Zero))
        throw new Win32Exception();
    try {
        Denied(Create(ref sa,mapping,primary),mapping ? "create_mapping" : "create_mutex");
        IntPtr own = Create(ref sa,mapping,sid);
        if (own == IntPtr.Zero) throw new Win32Exception();
        try {
            if (Marshal.GetLastWin32Error()==183) throw new InvalidOperationException("Alternate name occupied");
            IntPtr duplicate = Create(ref sa,mapping,sid);
            int error = Marshal.GetLastWin32Error();
            if (duplicate == IntPtr.Zero) throw new Win32Exception(error);
            CloseHandle(duplicate);
            if (error != 183) throw new InvalidOperationException("Expected existing alternate object");
        } finally { CloseHandle(own); }
    } finally { LocalFree(sa.descriptor); }
 }

 public static int Main(string[] args) {
    try {
        string primary = args[0];
        using (WindowsIdentity identity = WindowsIdentity.GetCurrent()) {
            string sid = identity.User.Value;
            if (sid != args[1] || sid == primary ||
                new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator))
                throw new InvalidOperationException("Unexpected identity or administrator token");
            Console.WriteLine("alternate_sid="+sid);
            Console.WriteLine("alternate_logon="+LogonSid());
            foreach (string target in args[2].Split(','))
                Console.WriteLine(target+" "+Check(Int32.Parse(target.Substring(1)),target[0]=='t'));
            Denied(OpenMutex(1,false,@"Global\NOVA.Desktop.Instance."+primary),"mutex");
            Denied(OpenFileMapping(4,false,@"Local\NOVA.Desktop.Owner."+primary),"mapping");
            Denied(OpenFileMapping(2,false,@"Local\NOVA.Desktop.Owner."+primary),"mapping_write");
            Namespace(false,primary,sid);
            Namespace(true,primary,sid);
            Console.WriteLine("primary_forgery=access_denied");
            Console.WriteLine("alternate_namespace=independent");
        }
        return 0;
    } catch (Exception error) {
        Console.Error.WriteLine(error.Message);
        return 1;
    }
 }
}

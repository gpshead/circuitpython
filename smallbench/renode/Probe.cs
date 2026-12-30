// Watches unmodified firmware from outside: captures what Python prints, and takes exact
// instruction counts and C stack depth between markers that the benchmark prints:
//     print("@B name")   begin        print("@E name")   end
// Nothing is added to the firmware, so nothing here costs it an instruction or a byte.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using Antmicro.Renode.Core;
using Antmicro.Renode.Peripherals.Bus;
using Antmicro.Renode.Peripherals.CPU;
using Antmicro.Renode.Time;

namespace Antmicro.Renode.Peripherals.Miscellaneous
{
    public class Probe : IDoubleWordPeripheral, IKnownSize
    {
        public Probe(IMachine machine, CortexM cpu)
        {
            this.machine = machine;
            this.cpu = cpu;
        }

        // stdoutHook: address of mp_hal_stdout_tx_strn_cooked(const char *str, size_t len).
        // stackLow..stackTop: the region the firmware reserves for the C stack. Its lowest word
        // holds the firmware's own overflow canary, so it is neither painted nor counted.
        public void Watch(string outPath, ulong stdoutHook, uint stackLow, uint stackTop, bool profile)
        {
            output = new StreamWriter(outPath) { AutoFlush = true };
            this.stackLow = stackLow + 4;
            this.stackTop = stackTop;
            cpu.AddHook(stdoutHook, (_, __) => OnStdout());
            Paint(stackTop);
            this.profile = profile;
        }

        // Run until the program finishes or maxSeconds of emulated time have passed.
        public void RunUntilDone(double maxSeconds)
        {
            var emulation = EmulationManager.Instance.CurrentEmulation;
            for(var t = 0.0; t < maxSeconds && !Done; t += 0.02)
            {
                emulation.RunFor(TimeInterval.FromMilliseconds(20));
            }
            Emit("{\"finished\":" + (Done ? "true" : "false") + ",\"insns\":" + cpu.ExecutedInstructions + ",\"pc\":" + cpu.PC.RawValue + "}");
            output.Dispose();
        }

        // Save RAM and the registers once, when a line with this start has been printed.
        public void SnapshotAt(string start, string path, ulong ram, int size)
        {
            snapshotAt = start;
            snapshot = () =>
            {
                File.WriteAllBytes(path + ".ram", machine.SystemBus.ReadBytes(ram, size));
                File.WriteAllLines(path + ".regs", cpu.GetRegisters().Select(r => r.Index + " " + cpu.GetRegister(r.Index).RawValue));
            };
        }

        public void SaveMemory(string path, ulong address, int length)
        {
            File.WriteAllBytes(path, machine.SystemBus.ReadBytes(address, length));
        }

        public void Reset() { }
        public uint ReadDoubleWord(long offset) => Done ? 1u : 0u;
        public void WriteDoubleWord(long offset, uint value) { }
        public long Size => 4;
        public bool Done { get; private set; }

        private void OnStdout()
        {
            var address = cpu.GetRegister(0).RawValue;
            var length = (int)cpu.GetRegister(1).RawValue;
            if(length <= 0 || length > 0x4000)
            {
                return;
            }
            var text = Encoding.UTF8.GetString(machine.SystemBus.ReadBytes(address, length));
            // An end marker takes effect before its text is processed, a begin marker after its
            // newline has been handed over, so both sit as close as possible to the benchmark.
            if(line.Length == 0 && text.StartsWith("@E "))
            {
                Stop(text.Substring(3).Trim());
            }
            foreach(var c in text)
            {
                if(c != '\n')
                {
                    line.Append(c);
                    continue;
                }
                var full = line.ToString().TrimEnd('\r');
                line.Clear();
                Emit("{\"line\":" + Quote(full) + ",\"insns\":" + cpu.ExecutedInstructions + "}");
                if(full.StartsWith("@B "))
                {
                    Start(full.Substring(3));
                }
                if(snapshot != null && full.StartsWith(snapshotAt))
                {
                    snapshot();
                    snapshot = null;
                }
                if(full.StartsWith("@Q") || full.Contains("Code done running") || full.Contains("Code stopped"))
                {
                    Done = true;
                }
            }
        }

        private void Start(string name)
        {
            var sp = (uint)cpu.SP.RawValue;
            Emit("{\"begin\":" + Quote(name) + ",\"stack_before\":" + Depth() + ",\"stack_now\":" + (stackTop - sp) + "}");
            Paint(sp - 64); // an interrupt's frame may already be below the stack pointer
            blocks.Clear();
            counting = true;
            if(profile)
            {
                cpu.SetHookAtBlockBegin(OnBlock); // called with an address and a number of instructions
            }
            startInsns = cpu.ExecutedInstructions;
            startTime = machine.ElapsedVirtualTime.TimeElapsed.TotalMicroseconds;
        }

        private void Stop(string name)
        {
            var insns = cpu.ExecutedInstructions - startInsns;
            var time = machine.ElapsedVirtualTime.TimeElapsed.TotalMicroseconds - startTime;
            counting = false;
            Emit("{\"end\":" + Quote(name) + ",\"insns\":" + insns + ",\"us\":" + time.ToString(System.Globalization.CultureInfo.InvariantCulture) + ",\"stack\":" + Depth() + "}");
            if(blocks.Count > 0)
            {
                var s = new StringBuilder("{\"profile\":" + Quote(name) + ",\"blocks\":[");
                var first = true;
                foreach(var kv in blocks)
                {
                    s.Append(first ? "[" : ",[").Append(kv.Key >> 32).Append(',').Append(kv.Key & 0xFFFFFFFF).Append(',').Append(kv.Value).Append(']');
                    first = false;
                }
                Emit(s.Append("]}").ToString());
            }
        }

        private void OnBlock(ulong pc, uint size)
        {
            if(!counting)
            {
                return;
            }
            var key = (pc << 32) | size;
            blocks.TryGetValue(key, out var n);
            blocks[key] = n + 1;
        }

        // Fill the unused part of the stack with a pattern; the lowest word that loses it later
        // shows how deep the stack went, interrupt handlers included.
        private void Paint(uint upTo)
        {
            upTo &= ~3u;
            var bytes = new byte[upTo - stackLow];
            Array.Fill(bytes, Pattern);
            machine.SystemBus.WriteBytes(bytes, stackLow);
        }

        private uint Depth()
        {
            var bytes = machine.SystemBus.ReadBytes(stackLow, (int)(stackTop - stackLow));
            var i = 0;
            while(i < bytes.Length && bytes[i] == Pattern)
            {
                i++;
            }
            return (uint)(bytes.Length - (i & ~3));
        }

        private void Emit(string json) => output.WriteLine(json);

        private static string Quote(string s)
        {
            var b = new StringBuilder("\"");
            foreach(var c in s)
            {
                if(c == '"' || c == '\\') b.Append('\\').Append(c);
                else if(c < ' ') b.Append("\\u").Append(((int)c).ToString("x4"));
                else b.Append(c);
            }
            return b.Append('"').ToString();
        }

        private const byte Pattern = 0xA7;
        private readonly IMachine machine;
        private readonly CortexM cpu;
        private readonly StringBuilder line = new StringBuilder();
        private readonly Dictionary<ulong, ulong> blocks = new Dictionary<ulong, ulong>();
        private StreamWriter output;
        private Action snapshot;
        private string snapshotAt;
        private uint stackLow, stackTop;
        private bool counting, profile;
        private ulong startInsns;
        private double startTime;
    }
}

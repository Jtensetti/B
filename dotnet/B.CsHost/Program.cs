// B.CsHost: a C# assembly as a relative of B. Reads public static methods by reflection
// and invokes them across JSON lines. Usage: B.CsHost --describe <dll> | B.CsHost <dll>
using System.Globalization;
using System.Numerics;
using System.Reflection;
using System.Runtime.Loader;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;

static class Program
{
    static readonly JsonSerializerOptions Json = new()
    {
        IncludeFields = true,
        Converters = { new ByteArrayAsNumbers(), new OffsetAsText(), new ExactInteger() }
    };

    // The reflected signature is List[Int]. System.Text.Json normally treats
    // byte[] specially as base64, which disagrees with that signature.
    sealed class ByteArrayAsNumbers : JsonConverter<byte[]>
    {
        public override byte[] Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options)
        {
            if (reader.TokenType != JsonTokenType.StartArray)
                throw new JsonException("Expected a list of bytes");
            var bytes = new List<byte>();
            while (reader.Read())
            {
                if (reader.TokenType == JsonTokenType.EndArray) return bytes.ToArray();
                if (reader.TokenType != JsonTokenType.Number || !reader.TryGetByte(out byte value))
                    throw new JsonException($"Byte at index {bytes.Count} must be an integer from 0 to 255");
                bytes.Add(value);
            }
            throw new JsonException("Incomplete list of bytes");
        }

        public override void Write(Utf8JsonWriter writer, byte[] value, JsonSerializerOptions options)
        {
            writer.WriteStartArray();
            foreach (byte item in value) writer.WriteNumberValue(item);
            writer.WriteEndArray();
        }
    }

    // A round-trip string keeps the original offset and every 100 ns tick.
    sealed class OffsetAsText : JsonConverter<DateTimeOffset>
    {
        public override DateTimeOffset Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options)
        {
            var text = reader.TokenType == JsonTokenType.String ? reader.GetString() : null;
            if (text == null ||
                !DateTimeOffset.TryParseExact(text, "O", CultureInfo.InvariantCulture, DateTimeStyles.None, out var value) ||
                text != value.ToString("O", CultureInfo.InvariantCulture))
                throw new JsonException("Expected a round-trip DateTimeOffset with seven fractional digits and a numeric offset");
            return value;
        }

        public override void Write(Utf8JsonWriter writer, DateTimeOffset value, JsonSerializerOptions options) =>
            writer.WriteStringValue(value.ToString("O", CultureInfo.InvariantCulture));
    }

    // The Bee wire value is a JSON integer, not a string or a double.
    sealed class ExactInteger : JsonConverter<BigInteger>
    {
        public override BigInteger Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options)
        {
            if (reader.TokenType != JsonTokenType.Number)
                throw new JsonException("Expected an exact integer for BigInteger");
            using var value = JsonDocument.ParseValue(ref reader);
            if (!BigInteger.TryParse(value.RootElement.GetRawText(), NumberStyles.AllowLeadingSign,
                                     CultureInfo.InvariantCulture, out var integer))
                throw new JsonException("Expected an exact integer for BigInteger");
            return integer;
        }

        public override void Write(Utf8JsonWriter writer, BigInteger value, JsonSerializerOptions options) =>
            writer.WriteRawValue(value.ToString(CultureInfo.InvariantCulture));
    }

    sealed class ProviderContext(string path) : AssemblyLoadContext
    {
        readonly AssemblyDependencyResolver resolver = new(path);

        protected override Assembly? Load(AssemblyName name)
        {
            string? resolved = resolver.ResolveAssemblyToPath(name);
            return resolved is null ? null : LoadFromAssemblyPath(resolved);
        }
    }

    static Assembly LoadProvider(string path)
    {
        string fullPath = Path.GetFullPath(path);
        return new ProviderContext(fullPath).LoadFromAssemblyPath(fullPath);
    }

    static string? BType(Type t)
    {
        var u = Nullable.GetUnderlyingType(t);
        if (u != null) { var inner = BType(u); return inner == null ? null : $"Option[{inner}]"; }
        if (t == typeof(sbyte) || t == typeof(byte) || t == typeof(short) || t == typeof(ushort)
            || t == typeof(int) || t == typeof(uint) || t == typeof(long) || t == typeof(ulong)
            || t == typeof(BigInteger)) return "Int";
        if (t == typeof(double) || t == typeof(float) || t == typeof(decimal)) return "Float";
        if (t == typeof(string) || t == typeof(Guid) || t == typeof(DateTimeOffset) || t == typeof(DateOnly) || t == typeof(TimeOnly)) return "Text";
        if (t == typeof(bool)) return "Bool";
        if (t.IsArray && t.GetArrayRank() == 1) { var e = BType(t.GetElementType()!); return e == null ? null : $"List[{e}]"; }
        if (t.IsGenericType)
        {
            var def = t.GetGenericTypeDefinition();
            var a = t.GetGenericArguments();
            if (def == typeof(List<>) || def == typeof(IReadOnlyList<>) || def == typeof(IList<>) || def == typeof(IEnumerable<>))
            { var e = BType(a[0]); return e == null ? null : $"List[{e}]"; }
            if ((def == typeof(Dictionary<,>) || def == typeof(IReadOnlyDictionary<,>) || def == typeof(IDictionary<,>)) && a[0] == typeof(string))
            { var v = BType(a[1]); return v == null ? null : $"Dict[Text, {v}]"; }
        }
        return null;
    }

    static Type? TaskResultType(Type type) =>
        type.IsGenericType && type.GetGenericTypeDefinition() == typeof(Task<>)
            ? type.GetGenericArguments()[0] : null;

    static string? BResultType(Type type) => BType(TaskResultType(type) ?? type);

    static object? Invoke(MethodInfo method, object?[] values)
    {
        object? result;
        try { result = method.Invoke(null, values); }
        catch (TargetInvocationException e) when (e.InnerException != null) { throw e.InnerException; }
        if (TaskResultType(method.ReturnType) == null) return result;
        if (result is not Task task)
            throw new InvalidOperationException("The C# function returned no task");
        task.GetAwaiter().GetResult();
        return method.ReturnType.GetProperty(nameof(Task<int>.Result))!.GetValue(task);
    }

    static IEnumerable<(Type type, MethodInfo method)> Methods(Assembly asm)
    {
        foreach (var type in asm.GetExportedTypes().Where(t => t.IsClass && t.IsAbstract && t.IsSealed).OrderBy(t => t.Name))
        {
            var all = type.GetMethods(BindingFlags.Public | BindingFlags.Static | BindingFlags.DeclaredOnly)
                .Where(m => !m.IsSpecialName && !m.IsGenericMethod).ToList();
            foreach (var m in all.Where(m => all.Count(o => o.Name == m.Name) == 1).OrderBy(m => m.Name))
                yield return (type, m);
        }
    }

    static IEnumerable<(string name, MethodInfo method)> Exports(Assembly asm)
    {
        foreach (var group in Methods(asm).GroupBy(x => (x.type.Name, x.method.Name)))
        {
            // Keep each previous short alias that resolves to only one method.
            if (group.Count() == 1) yield return (group.Key.Item1, group.Single().method);
            foreach (var (type, method) in group.OrderBy(x => x.type.FullName, StringComparer.Ordinal))
            {
                if (!type.IsNested && type.Namespace is not null && type.FullName is string qualified)
                    yield return (qualified, method);
            }
        }
    }

    static int Main(string[] args)
    {
        if (args.Length == 2 && args[0] == "--describe")
        {
            var asm = LoadProvider(args[1]);
            var outList = new JsonArray();
            foreach (var (type, m) in Exports(asm))
            {
                var ps = m.GetParameters().Select(p => BType(p.ParameterType)).ToList();
                var r = BResultType(m.ReturnType);
                if (r == null || ps.Any(p => p == null) || m.GetParameters().Any(p => p.IsOut || p.ParameterType.IsByRef)) continue;
                // Trailing parameters with default values may be omitted by callers.
                var required = m.GetParameters().Count(p => !p.HasDefaultValue);
                outList.Add(new JsonObject { ["type"] = type, ["name"] = m.Name, ["params"] = new JsonArray(ps.Select(p => (JsonNode)p!).ToArray()), ["result"] = r, ["required"] = required });
            }
            Console.WriteLine(new JsonObject { ["functions"] = outList }.ToJsonString());
            return 0;
        }
        if (args.Length != 1) { Console.Error.WriteLine("usage: B.CsHost [--describe] <dll>"); return 2; }
        var assembly = LoadProvider(args[0]);
        var table = Exports(assembly).ToDictionary(x => x.name + "." + x.method.Name, x => x.method, StringComparer.Ordinal);
        string? line;
        while ((line = Console.ReadLine()) is not null)
        {
            JsonObject reply;
            try
            {
                var q = JsonNode.Parse(line)!.AsObject();
                var key = q["type"]!.GetValue<string>() + "." + q["method"]!.GetValue<string>();
                if (!table.TryGetValue(key, out var m)) throw new InvalidOperationException("unknown method " + key);
                var ps = m.GetParameters();
                var a = q["args"]!.AsArray();
                var required = ps.Count(p => !p.HasDefaultValue);
                if (a.Count < required || a.Count > ps.Length) throw new ArgumentException($"{key} expects {ps.Length} arguments");
                var values = ps.Select((p, i) => i >= a.Count ? p.DefaultValue : a[i] == null ? null : a[i]!.Deserialize(p.ParameterType, Json)).ToArray();
                object? result = Invoke(m, values);
                reply = new JsonObject { ["ok"] = true, ["value"] = JsonSerializer.SerializeToNode(result, Json) };
            }
            catch (Exception e)
            {
                reply = new JsonObject { ["ok"] = false, ["error"] = e.GetType().Name + ": " + e.Message };
            }
            Console.WriteLine(reply.ToJsonString());
        }
        return 0;
    }
}

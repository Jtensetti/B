namespace DeviceFeed;

public static class Batch
{
    private static readonly string[] Reports = {
        "{\"enabled\":true,\"samples\":[4,8,2]}",
        "{\"enabled\":false,\"samples\":[91]}",
        "{\"enabled\":true,\"samples\":[]}",
        "{\"enabled\":true,\"samples\":[13,3]}"
    };

    public static long Read(long n)
    {
        long total = 0;
        for (long i = 0; i < n; i++)
        {
            using var doc = System.Text.Json.JsonDocument.Parse(Reports[(int)((3 * i + 1) % 4)]);
            var report = doc.RootElement;
            if (report.GetProperty("enabled").GetBoolean())
                foreach (var value in report.GetProperty("samples").EnumerateArray())
                    total += value.GetInt32();
        }
        return total;
    }
}

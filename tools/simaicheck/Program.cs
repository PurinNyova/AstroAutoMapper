// Ground-truth validity: parse every &inote_N of each maidata.txt with SimaiSharp (AstroDX's parser).
// usage: simaicheck <maidata.txt|dir> ...   prints one JSON line per chart; exit 1 if any fails.
using System.Text.Json;
using SimaiSharp;

var files = args.SelectMany(a => Directory.Exists(a)
    ? Directory.GetFiles(a, "maidata.txt", SearchOption.AllDirectories) : new[] { a });
var bad = 0;
string Err(Exception e) => e.GetType().Name + ": " + e.Message;
foreach (var f in files)
{
    List<KeyValuePair<string, string>> pairs;
    try
    {
        using var simai = new SimaiFile(new FileInfo(f));
        pairs = simai.ToKeyValuePairs().ToList();
    }
    catch (Exception e)   // SimaiFile itself can throw on odd headers
    {
        bad++;
        Console.WriteLine(JsonSerializer.Serialize(new { file = f, key = "(file)", ok = false, error = Err(e) }));
        continue;
    }
    foreach (var (key, value) in pairs)
    {
        if (!key.StartsWith("inote_") || string.IsNullOrWhiteSpace(value)) continue;
        try
        {
            var ch = SimaiConvert.Deserialize(value);
            var notes = ch.NoteCollections.Sum(c => c.Count);
            var slides = ch.NoteCollections.Sum(c => c.Sum(n => n.slidePaths.Count));
            Console.WriteLine(JsonSerializer.Serialize(new { file = f, key, ok = true, notes, slides,
                collections = ch.NoteCollections.Length }));
        }
        catch (Exception e)
        {
            bad++;
            Console.WriteLine(JsonSerializer.Serialize(new { file = f, key, ok = false, error = Err(e) }));
        }
    }
}
return bad > 0 ? 1 : 0;

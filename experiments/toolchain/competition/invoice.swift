import Foundation

struct Entry: Decodable {
    let amount_cents: Int64
    let status: String
}

struct Report: Encodable {
    let rows: Int
    var settled_count = 0
    var settled_cents: Int64 = 0
    var pending_count = 0
    var pending_cents: Int64 = 0
}

enum InvalidInvoice: Error { case invalid }

func rollup(_ data: Data) throws -> Report {
    let entries = try JSONDecoder().decode([Entry].self, from: data)
    guard entries.count <= 1_000_000 else { throw InvalidInvoice.invalid }
    var result = Report(rows: entries.count)
    for entry in entries {
        guard (0...1_000_000_000_000).contains(entry.amount_cents) else { throw InvalidInvoice.invalid }
        switch entry.status {
        case "pending":
            result.pending_count += 1
            result.pending_cents += entry.amount_cents
        case "settled":
            result.settled_count += 1
            result.settled_cents += entry.amount_cents
        default:
            throw InvalidInvoice.invalid
        }
    }
    return result
}

do {
    let input = try FileHandle.standardInput.readToEnd() ?? Data()
    let result = try rollup(input)
    var output = try JSONEncoder().encode(result)
    output.append(10)
    try FileHandle.standardOutput.write(contentsOf: output)
} catch {
    FileHandle.standardError.write(Data("invalid invoice input or output\n".utf8))
    exit(1)
}

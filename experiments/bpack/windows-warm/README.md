# Warm Windows launch of a source catalogue

The candidate checks directory membership and file types exactly, then reads each regular file's live NTFS identity and timestamps through a bounded number of simultaneous handles. The existing engine reads the same handles serially. The baseline is main at 6d60e4e37f16c11302661e149b869b60b16d2557.

On each of the two native Windows architectures, seal the contents of the Go 1.24.5 go/src/go catalogue and a client that lists the public type declarations in go/ast/scope.go. Both engines use the same archive, installed tree and empty executable search path. The expected output is “ast Scope,Object,ObjKind”. Run one warmup per engine, then seven alternating pairs. Record every duration from process creation to exit, exit code and output. Only the first workflow attempt may collect. This development control measures warm launch of an installed catalogue.

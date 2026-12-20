"""Single source of truth for stack-to-GitHub-language and scoring alias mappings."""

from __future__ import annotations

# key -> (GitHub Search language qualifier, scoring match aliases)
STACK_TABLE: dict[str, tuple[str, set[str]]] = {
    "python": ("Python", {"python", "py", "pypi"}),
    "py": ("Python", {"python", "py", "pypi"}),
    "typescript": ("TypeScript", {"typescript", "javascript", "ts", "js", "npm", "node", "nodejs"}),
    "ts": ("TypeScript", {"typescript", "javascript", "ts", "js", "npm", "node", "nodejs"}),
    "javascript": ("JavaScript", {"javascript", "typescript", "js", "ts", "npm", "node", "nodejs"}),
    "js": ("JavaScript", {"javascript", "typescript", "js", "ts", "npm", "node", "nodejs"}),
    "node": ("JavaScript", {"javascript", "typescript", "js", "ts", "npm", "node", "nodejs"}),
    "nodejs": ("JavaScript", {"javascript", "typescript", "js", "ts", "npm", "node", "nodejs"}),
    "go": ("Go", {"go", "golang"}),
    "golang": ("Go", {"go", "golang"}),
    "rust": ("Rust", {"rust", "cargo"}),
    "java": ("Java", {"java", "kotlin", "maven"}),
    "kotlin": ("Kotlin", {"kotlin", "java", "maven"}),
    "ruby": ("Ruby", {"ruby", "rubygems"}),
    "php": ("PHP", {"php", "packagist"}),
    "csharp": ("C#", {"c#", "csharp", "dotnet", "nuget"}),
    "c#": ("C#", {"c#", "csharp", "dotnet", "nuget"}),
    "dotnet": ("C#", {"c#", "csharp", "dotnet", "nuget"}),
    "cpp": ("C++", {"c++", "cpp", "c", "arduino", "platformio"}),
    "c++": ("C++", {"c++", "cpp", "c", "arduino", "platformio"}),
    "c": ("C", {"c", "c++", "cpp", "arduino", "platformio"}),
    "swift": ("Swift", {"swift", "swiftpm"}),
    "elixir": ("Elixir", {"elixir", "hex"}),
    "dart": ("Dart", {"dart", "flutter", "pub"}),
    "scala": ("Scala", {"scala", "sbt", "maven"}),
}

STACK_TO_GH_LANGUAGE: dict[str, str] = {k: v[0] for k, v in STACK_TABLE.items()}
STACK_ALIASES: dict[str, set[str]] = {k: set(v[1]) for k, v in STACK_TABLE.items()}

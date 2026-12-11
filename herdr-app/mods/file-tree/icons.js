// Which icon a file or folder gets, picked as VS Code picks one from an icon theme: the whole
// name first, then its extensions from the longest ("d.ts" before "ts"), then the default. The
// theme is Material Icon Theme's, which `just herdr-app` copies into mods/file-icons/ with its
// tables as map.json (FILE, FOLDER, NAMES, EXTS, FOLDERS, OPEN; keys in lower case, a key with
// a slash matching an entry inside a folder of that name). Its light-theme icons are not used.

export class IconTheme {
  // `map`: map.json, parsed. `at`: the folder the SVGs are in, relative to the app's home.
  constructor(map, at = "mods/file-icons") {
    this.map = map;
    this.at = at;
  }

  // `parent`: the name of the folder the entry is in, or null at the top.
  lookup(table, name, parent) {
    return (parent && table[`${parent}/${name}`]) || table[name] || null;
  }

  fileIcon(name, parent) {
    const n = name.toLowerCase(), p = parent?.toLowerCase() ?? null;
    let icon = this.lookup(this.map.NAMES, n, p);
    for (let dot = n.indexOf("."); !icon && dot !== -1; dot = n.indexOf(".", dot + 1)) icon = this.map.EXTS[n.slice(dot + 1)] ?? null;
    return `${this.at}/${icon ?? this.map.FILE}.svg`;
  }

  folderIcon(name, parent, open) {
    const closed = this.lookup(this.map.FOLDERS, name.toLowerCase(), parent?.toLowerCase() ?? null) ?? this.map.FOLDER;
    return `${this.at}/${open ? (this.map.OPEN[closed] ?? `${closed}-open`) : closed}.svg`;
  }
}

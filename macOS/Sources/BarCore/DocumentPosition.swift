/// Accessibility counts UTF-16 code units. The coordinator counts Unicode
/// scalars. A position inside a surrogate pair cannot be sent as a caret.
/// A selection is still a selection and cannot authorize replacement.
public enum DocumentPosition {
  public static func caret(in text: String, start: Int, length: Int) -> Int? {
    let size = text.utf16.count
    guard (0...size).contains(start), (0...(size - start)).contains(length) else { return nil }
    func boundary(_ offset: Int) -> String.Index? {
      let position = text.utf16.index(text.utf16.startIndex, offsetBy: offset)
      return position.samePosition(in: text.unicodeScalars)
    }
    guard let index = boundary(start), boundary(start + length) != nil else { return nil }
    return text.unicodeScalars.distance(from: text.unicodeScalars.startIndex, to: index)
  }
}

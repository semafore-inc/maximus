import MaximusKit
import SwiftUI

/// How many pictures leave, and how old the one of the last question was, as plain numbers.
struct PictureNumbersRows: View {
    let numbers: PictureNumbers

    var body: some View {
        LabeledContent("Pictures sent", value: numbers.rateText)
        LabeledContent("Age of the picture at the last question", value: numbers.ageText)
    }
}

"use client";

import * as React from "react";
import { DayPicker, type DayPickerProps } from "react-day-picker";
// 必须导入基础CSS
import "react-day-picker/style.css";

import { cn } from "./utils";

// 仅扩展className，无多余属性
export type CalendarProps = DayPickerProps & {
  className?: string;
};

function Calendar({
  className,
  showOutsideDays = true,
  ...props
}: CalendarProps) {
  return (
    <div className={cn("w-full", className)}>
      <DayPicker
        showOutsideDays={showOutsideDays}
        weekStartsOn={1} // 周一开头
        // 只保留最基础的样式，不碰布局
        className="w-full"
        {...props}
      />
    </div>
  );
}

export { Calendar };
export default Calendar;
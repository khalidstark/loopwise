import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import "./styles.css";
import Landing from "./pages/Landing";
import TeacherHome from "./pages/TeacherHome";
import NewLesson from "./pages/NewLesson";
import Lesson from "./pages/Lesson";
import { StudentHome, StudentJoin } from "./pages/Student";
import StudentLesson from "./pages/StudentLesson";
import How from "./pages/How";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/teach" element={<TeacherHome />} />
        <Route path="/teach/new" element={<NewLesson />} />
        <Route path="/teach/lesson/:id" element={<Lesson />} />
        <Route path="/how" element={<How />} />
        <Route path="/join" element={<StudentJoin />} />
        <Route path="/learn/:token" element={<StudentHome />} />
        <Route path="/learn/:token/lesson/:id" element={<StudentLesson />} />
        <Route path="*" element={<Landing />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
